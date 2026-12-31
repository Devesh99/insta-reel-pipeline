"""A single-user, loopback-only editor. No filesystem paths from HTTP are trusted."""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import shutil
import socket
import tempfile
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from .captions import MAX_TIMINGS_BYTES
from .kit import kit_bytes, reel_name
from .planner import Plan, build_plan, validate_brief
from .recipes import MAX_BRIEF_BYTES, example, load_briefs

STATIC = Path(__file__).with_name("studio")
ASSETS = {"index.html": "text/html", "studio.js": "text/javascript", "studio.css": "text/css",
          "mark.svg": "image/svg+xml", "portrait.svg": "image/svg+xml", "night.svg": "image/svg+xml"}
VIDEO_TYPES = {".mp4", ".mov", ".mkv", ".m4v", ".webm"}
IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp"}
UPLOAD_LIMIT = 2 * 1024**3
HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; "
        "form-action 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; "
        "media-src 'self' blob:"
    ),
}


def _error(message: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status, headers=HEADERS)


async def _local_only(request: Request, call_next) -> Response:
    host = request.headers.get("host", "")
    server = request.scope.get("server")
    allowed = {"127.0.0.1", "localhost"}
    if server:
        allowed = {f"{h}:{server[1]}" for h in allowed} | (allowed if server[1] == 80 else set())
    if host not in allowed or request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
        return _error("Open the local Studio address printed in your terminal.", 403)
    if request.headers.get("origin", f"http://{host}") != f"http://{host}":
        return _error("This request must come from the Studio window.", 403)
    if request.method == "POST":
        length = request.headers.get("content-length", "")
        if not length.isdecimal() or len(length) > 12 or "transfer-encoding" in request.headers:
            return _error("Supply a Content-Length header.", 411)
        upload = request.url.path == "/api/render"
        if int(length) > (UPLOAD_LIMIT if upload else MAX_BRIEF_BYTES):
            return _error("Keep all recording files together under 2 GiB." if upload else "Brief is too large.", 413)
        mime = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if mime != ("multipart/form-data" if upload else "application/json"):
            return _error("Send media using a form and briefs as JSON.", 415)
    response = await call_next(request)
    response.headers.update(HEADERS)
    return response


def _parse(raw: bytes | str) -> Any:
    try:
        return json.loads(raw)
    except (RecursionError, ValueError):
        raise ValueError("Check the JSON file. It must contain valid UTF-8 JSON.") from None


async def _json(request: Request) -> dict[str, Any]:
    raw = _parse(await request.body())
    if not isinstance(raw, dict):
        raise ValueError("Send a JSON object.")
    return raw


async def _asset(request: Request) -> Response:
    name = request.path_params.get("name", "index.html")
    if name not in ASSETS or not (STATIC / name).is_file():
        return _error("No such asset.", 404)
    return FileResponse(STATIC / name, media_type=ASSETS[name])


async def _start(request: Request) -> Response:
    return JSONResponse(request.app.state.start)


async def _plan(request: Request) -> Response:
    return JSONResponse(build_plan(await _json(request)))


def _kit_response(plan: Plan) -> Response:
    return Response(kit_bytes(plan), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{reel_name(plan)}-kit.zip"'})


async def _kit(request: Request) -> Response:
    return _kit_response(build_plan(await _json(request)))


async def _compare(request: Request) -> Response:
    from .insights import compare_hooks

    data = await _json(request)
    if not all(isinstance(data.get(key), dict) for key in ("a", "b")):
        raise ValueError("Enter the Insights for both A and B.")
    return JSONResponse(compare_hooks(data["a"], data["b"]))


def _save_media(item: Any, path: Path, allowed: set[str]) -> Path:
    if not isinstance(item, UploadFile) or not item.filename or not item.size:
        raise ValueError("Choose a nonempty recording or clip.")
    suffix = Path(item.filename).suffix.lower()
    if suffix not in allowed:
        raise ValueError("Choose a file ending in " + ", ".join(sorted(allowed)) + ".")
    target = path.with_suffix(suffix)
    with target.open("xb") as out:
        shutil.copyfileobj(item.file, out, length=1024 * 1024)
    return target


async def _run_job(state, job_id: str, media: tempfile.TemporaryDirectory,
                   plan: Plan, **options: Any) -> None:
    from .render import render_reel

    try:
        async with state.encoder:
            state.jobs[job_id] = {"status": "rendering"}
            result = await run_in_threadpool(
                render_reel, plan, output=state.folder / f"{job_id}.mp4", **options,
            )
        state.jobs[job_id] = {
            "status": "done", "url": f"/api/jobs/{job_id}/reel.mp4",
            "kit_url": f"/api/jobs/{job_id}/kit.zip", "warnings": result["warnings"],
            "plan": result["plan"],
        }
    except (OSError, ValueError) as exc:
        state.jobs[job_id] = {"status": "error", "error": str(exc)}
    except Exception:
        logging.exception("Studio render failed")
        state.jobs[job_id] = {"status": "error", "error": "Render failed. Check the local terminal for details."}
    finally:
        await run_in_threadpool(media.cleanup)


async def _render(request: Request) -> Response:
    state = request.app.state
    if not state.start["media"]["available"]:
        return _error("FFmpeg is unavailable. Run the doctor command for details.", 503)
    if len(state.tasks) >= 3:
        return _error("Wait for one of the current exports to finish.", 429)
    work = tempfile.TemporaryDirectory(dir=state.folder)
    folder = Path(work.name)
    try:
        async with request.form(max_files=26, max_fields=3, max_part_size=MAX_BRIEF_BYTES) as form:
            if not isinstance(form.get("brief"), str):
                raise ValueError("Include a brief with your recording.")
            transcript = form.get("words")
            words = None
            if transcript is not None:
                if not isinstance(transcript, UploadFile) or (transcript.size or 0) > MAX_TIMINGS_BYTES:
                    raise ValueError("Choose a word timestamp JSON file up to 2 MiB.")
                words = _parse(await transcript.read())
            plan = build_plan(_parse(form["brief"]), words=words)
            clips = form.getlist("broll")
            if len(clips) > 24:
                raise ValueError("Choose up to 24 cutaways.")
            source = await run_in_threadpool(_save_media, form.get("source"), folder / "take", VIDEO_TYPES)
            broll = [
                await run_in_threadpool(_save_media, item, folder / f"clip_{i}", IMAGE_TYPES | VIDEO_TYPES)
                for i, item in enumerate(clips)
            ]
            for option in ("preview", "trim"):
                if form.get(option, "true") not in ("true", "false"):
                    raise ValueError(f"Use true or false for {option}.")
            preview, trim = form.get("preview", "true") == "true", form.get("trim", "true") == "true"
        job_id = secrets.token_hex(16)
        state.jobs[job_id] = {"status": "queued"}
        task = asyncio.create_task(_run_job(
            state, job_id, work, plan, source=source, broll=broll, preview=preview, trim=trim,
            focus_y=plan["focus_y"],
        ))
        state.tasks.add(task)
        task.add_done_callback(state.tasks.discard)
    except BaseException:
        work.cleanup()
        raise
    return JSONResponse({"id": job_id}, status_code=202)


async def _job(request: Request) -> Response:
    state = request.app.state
    job_id = request.path_params["job_id"]
    job = state.jobs.get(job_id)
    if not job:
        return _error("Export not found. Keep the original Studio window running.", 404)
    item = request.path_params.get("item")
    if not item:
        return JSONResponse(job)
    if job["status"] == "done":
        if item == "kit.zip":
            return _kit_response(job["plan"])
        if item == "reel.mp4":
            return FileResponse(state.folder / f"{job_id}.mp4", media_type="video/mp4",
                                filename=f'{reel_name(job["plan"])}.mp4', content_disposition_type="inline")
    return _error("No such export.", 404)


async def _handle_error(request: Request, exc: Exception) -> Response:
    if isinstance(exc, HTTPException):
        return _error(exc.detail, exc.status_code)
    return _error(str(exc))


def create_app(recipes: list[Path] | None = None) -> Starlette:
    from .render import media_status

    examples = []
    for path in recipes or []:
        for brief in load_briefs(path):
            examples.append(validate_brief(brief).model_dump())
    examples.append(validate_brief(example()).model_dump())
    status = media_status()

    @asynccontextmanager
    async def lifespan(app: Starlette):
        with tempfile.TemporaryDirectory(prefix="reel-studio-") as temp:
            app.state.folder = Path(temp)
            app.state.jobs = {}
            app.state.encoder = asyncio.Semaphore(1)
            app.state.tasks = set()
            try:
                yield
            finally:
                if app.state.tasks:
                    await asyncio.gather(*app.state.tasks, return_exceptions=True)

    app = Starlette(
        routes=[
            Route("/", _asset), Route("/{name}", _asset), Route("/api/start", _start),
            Route("/api/plan", _plan, methods=["POST"]), Route("/api/kit", _kit, methods=["POST"]),
            Route("/api/compare", _compare, methods=["POST"]), Route("/api/render", _render, methods=["POST"]),
            Route("/api/jobs/{job_id}", _job), Route("/api/jobs/{job_id}/{item}", _job),
        ],
        middleware=[Middleware(BaseHTTPMiddleware, dispatch=_local_only)],
        lifespan=lifespan, exception_handlers={ValueError: _handle_error, HTTPException: _handle_error},
    )
    app.state.start = {"examples": examples, "media": {"available": status["available"], "error": status.get("error", "")}}
    return app


def serve(recipes: list[Path], *, port: int = 0, open_browser: bool = True) -> None:
    import uvicorn

    if not 0 <= port <= 65535:
        raise ValueError("Use port 0 for automatic selection, or a port between 1 and 65535.")
    app = create_app(recipes)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", port))
        sock.listen()
        url = f"http://127.0.0.1:{sock.getsockname()[1]}/"
        print(f"\nReel Studio is local to this computer. Open {url}\n"
              "Save your exports before closing. Press Ctrl+C here to stop.\n", flush=True)
        if open_browser:
            webbrowser.open(url)
        config = uvicorn.Config(app, log_level="warning", proxy_headers=False, access_log=False, ws="none")
        uvicorn.Server(config).run(sockets=[sock])
