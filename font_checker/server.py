from __future__ import annotations

import csv
from io import BytesIO, StringIO
import json
from pathlib import Path
import secrets
import threading
import time
from urllib.parse import quote

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, Response, JSONResponse

from .engine import Deck, LANGUAGES, validate_rules
from .page_numbers import inspect_bytes, page_report
from starlette.concurrency import run_in_threadpool
from .session import Session, apply_action
from .constants import EXTENSION_ORIGIN, MAX_FILE_BYTES, MAX_FILE_MB, FILE_TOO_LARGE
from .font_settings import BUILTINS, empty_settings, read_settings, validate_settings
from .task_store import save_json
from . import __version__, mcp_manager

STATIC = Path(__file__).parent / "static"
STATUS_NAMES = {"ok": "符合", "mismatch": "不符合", "review": "待确认", "fixed": "已修正", "retained": "保留原样", "skipped": "已跳过"}



def create_app(preferences_path: Path | None = None):
    app = FastAPI(title="PPT 字体检查与统一", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.token = secrets.token_urlsafe(32)
    app.state.sessions = {}
    app.state.lock = threading.RLock()
    app.state.shutdown = None
    settings_path = preferences_path.with_name("fonts.json") if preferences_path else None
    app.state.fonts = empty_settings()
    app.state.preferences = {}
    if preferences_path and preferences_path.exists():
        try:
            saved = json.loads(preferences_path.read_text("utf-8"))
            app.state.preferences = {"rules": validate_rules(saved["rules"]), "primary": saved["primary"]}
        except (OSError, ValueError, KeyError, TypeError):
            pass

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        hostname = request.url.hostname
        if hostname not in {"127.0.0.1", "localhost", "testserver"}:
            return JSONResponse({"detail": "仅支持本机访问。"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and origin not in {str(request.base_url).rstrip("/"), EXTENSION_ORIGIN}:
            return JSONResponse({"detail": "不允许跨站访问。"}, status_code=403)
        if request.method == "OPTIONS" and origin == EXTENSION_ORIGIN:
            return Response(status_code=204, headers={
                "Access-Control-Allow-Origin": EXTENSION_ORIGIN,
                "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
                "Access-Control-Allow-Headers": "Content-Type, X-Session-Token",
                "Vary": "Origin",
            })
        if request.url.path.startswith("/api/"):
            supplied = request.headers.get("x-session-token", "")
            if not secrets.compare_digest(supplied, app.state.token):
                return JSONResponse({"detail": "会话无效，请刷新工具页面。"}, status_code=403)
        response = await call_next(request)
        if origin == EXTENSION_ORIGIN:
            response.headers["Access-Control-Allow-Origin"] = EXTENSION_ORIGIN
            response.headers["Access-Control-Expose-Headers"] = "X-Verification, Content-Disposition"
            response.headers["Vary"] = "Origin"
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        return response

    @app.exception_handler(ValueError)
    async def invalid_input(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    def session_for(id_):
        current = app.state.sessions.get(id_)
        if current is None:
            raise HTTPException(404, "文件会话已过期，请重新选择文件。")
        current.touched = time.monotonic()
        return current

    @app.get("/api/mcp")
    def mcp_status():
        return mcp_manager.overview()

    @app.post("/api/mcp/test")
    def mcp_test():
        return mcp_manager.test_connection()

    @app.post("/api/mcp/clients/{client_id}")
    def mcp_change(client_id: str, body: dict):
        if set(body) != {"operation", "revision"} or not all(isinstance(v, str) for v in body.values()):
            raise ValueError("无效的 MCP 管理请求。")
        return mcp_manager.change(client_id, body["operation"], body["revision"])

    @app.get("/api/health")
    def health():
        return {"application": "ppt-font-checker", "version": __version__}

    @app.get("/", response_class=HTMLResponse)
    def index():
        html = (STATIC / "index.html").read_text("utf-8").replace("__SESSION_TOKEN__", app.state.token)
        return html.replace("__MAX_FILE_MB__", str(MAX_FILE_MB))

    @app.get("/static/{filename}")
    def asset(filename: str):
        if filename not in {"app.js", "style.css"}:
            raise HTTPException(404)
        return Response((STATIC / filename).read_bytes(), media_type="text/javascript" if filename.endswith(".js") else "text/css")

    async def read_upload(request, filename):
        name = filename.replace("\\", "/").split("/")[-1]
        if not name.lower().endswith(".pptx"):
            raise ValueError("请选择 .pptx 文件，暂不支持旧版 .ppt。")
        if len(name) > 240:
            raise ValueError("文件名过长。")
        if int(request.headers.get("content-length", "0")) > MAX_FILE_BYTES:
            raise HTTPException(413, FILE_TOO_LARGE)
        with BytesIO() as buffer:
            async for chunk in request.stream():
                if buffer.tell() + len(chunk) > MAX_FILE_BYTES:
                    raise HTTPException(413, FILE_TOO_LARGE)
                buffer.write(chunk)
            return name, buffer.getvalue()

    @app.post("/api/page-numbers")
    async def check_page_numbers(request: Request, filename: str):
        _, data = await read_upload(request, filename)
        return await run_in_threadpool(inspect_bytes, data)

    @app.post("/api/open")
    async def open_file(request: Request, filename: str, rules: str, primary: str = "zh"):
        try:
            rule_values = validate_rules(json.loads(rules))
        except json.JSONDecodeError as exc:
            raise ValueError("字体规则格式不正确。") from exc
        name, data = await read_upload(request, filename)
        deck = await run_in_threadpool(Deck, data, primary)
        numbers = await run_in_threadpool(page_report, deck)
        with app.state.lock:
            for key, session in list(app.state.sessions.items()):
                if time.monotonic() - session.touched > 3600:
                    del app.state.sessions[key]
            if len(app.state.sessions) >= 4:
                oldest = min(app.state.sessions, key=lambda key: app.state.sessions[key].touched)
                del app.state.sessions[oldest]
            id_ = secrets.token_urlsafe(20)
            session = Session(deck, name, rule_values)
            app.state.sessions[id_] = session
            app.state.preferences = {"rules": rule_values, "primary": primary}
            if preferences_path:
                try:
                    preferences_path.parent.mkdir(parents=True, exist_ok=True)
                    temporary = preferences_path.with_suffix(".tmp")
                    temporary.write_text(json.dumps(app.state.preferences, ensure_ascii=False, indent=2), "utf-8")
                    temporary.replace(preferences_path)
                except OSError:
                    pass  # Failure to save defaults must not lose the loaded deck.
            return {"session_id": id_, "page_numbers": numbers, **session.report()}

    @app.get("/api/preferences")
    def preferences():
        return app.state.preferences

    @app.get("/api/fonts")
    def get_fonts():
        with app.state.lock:
            settings = read_settings(settings_path) if settings_path else app.state.fonts
            return {"builtins": BUILTINS, "fonts": settings}

    @app.post("/api/fonts")
    def set_fonts(body: dict):
        clean = validate_settings(body)
        with app.state.lock:
            if settings_path:
                try:
                    settings_path.parent.mkdir(parents=True, exist_ok=True)
                    save_json(settings_path, clean)
                except OSError as exc:
                    raise HTTPException(500, "未能保存字体设置，请检查本机目录写入权限。") from exc
            app.state.fonts = clean
        return {"builtins": BUILTINS, "fonts": clean}

    @app.get("/api/sessions/{id_}")
    def get_session(id_: str):
        with app.state.lock:
            return session_for(id_).report()

    @app.post("/api/sessions/{id_}/actions")
    def action(id_: str, body: dict):
        with app.state.lock:
            session = session_for(id_)
            return apply_action(session, body)

    @app.post("/api/sessions/{id_}/export")
    def export(id_: str):
        with app.state.lock:
            session = session_for(id_)
            data, verification = session.deck.export(session.rules, session.actions)
            name = session.filename[:-5] + "_字体统一.pptx"
        return Response(data, media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation", headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(name),
            "X-Verification": quote(json.dumps(verification, ensure_ascii=False)),
        })

    @app.get("/api/sessions/{id_}/report")
    def csv_report(id_: str):
        with app.state.lock:
            session = session_for(id_)
            payload = session.report()
            stream = StringIO(newline="")
            writer = csv.writer(stream)
            writer.writerow(["页码", "对象", "位置", "文字", "语言", "当前字体", "目标字体", "状态", "说明", "字体来源", "片段字体类型", "主体字体"])
            def safe(value):
                value = str(value or "")
                return "'" + value if value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")) else value
            for row in payload["rows"]:
                writer.writerow([safe(value) for value in [row["slide"], row["object_name"], row["location"], row["text"], LANGUAGES.get(row["language"], "待确认"), row["actual"], row["expected"], STATUS_NAMES[row["status"]], row["reason"], row["font_source"],
                        {"latin": "西文", "ea": "东亚"}.get(row["font_slot"]), row["body_font"]]])
            for item in payload["coverage"]:
                writer.writerow([safe(value) for value in [item["slide"], item["object_name"], "", "", "", "", "", "未覆盖", item["reason"], "", "", ""]])
            name = session.filename[:-5] + "_字体检查报告.csv"
        return Response(b"\xef\xbb\xbf" + stream.getvalue().encode("utf-8"), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name)})

    @app.delete("/api/sessions/{id_}")
    def close_session(id_: str):
        with app.state.lock:
            app.state.sessions.pop(id_, None)
        return {"ok": True}

    @app.post("/api/shutdown")
    def shutdown():
        if app.state.shutdown:
            threading.Timer(0.3, app.state.shutdown).start()
        return {"ok": True}

    return app
