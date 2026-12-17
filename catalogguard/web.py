from __future__ import annotations

import os
import unicodedata
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import ai
from .excel import export_xlsx
from .inputs import MAX_BYTES, CatalogGuardError, parse_pair
from .rules import build_report
from .storage import get_run, init_db, list_runs, save_report

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = ROOT / "data" / "catalogguard.sqlite3"
DEMO_DIR = ROOT / "demo"
STATIC_DIR = Path(__file__).resolve().parent / "static"
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def resolve_db_path(db_path: str | Path | None = None) -> Path:
    if db_path is not None:
        return Path(db_path)
    env_path = os.environ.get("CATALOGGUARD_DB", "").strip()
    if env_path:
        return Path(env_path)
    return DEFAULT_DB_PATH


_FALLBACK_NAMES = {"supplier": "supplier.csv", "cards": "cards.csv"}


def _safe_upload_name(value, field: str) -> str:
    fallback = _FALLBACK_NAMES[field]
    raw = getattr(value, "filename", None)
    if not isinstance(raw, str):
        return fallback
    name = raw.replace("\\", "/").rsplit("/", 1)[-1]
    if len(name) >= 2 and name[1] == ":" and name[0].isascii() and name[0].isalpha():
        name = name[2:]
    name = "".join(ch for ch in name if unicodedata.category(ch) not in {"Cc", "Cf"}).strip()
    if not name or name in {".", ".."}:
        return fallback
    return name


async def _read_upload(value, field: str) -> tuple[bytes, str]:
    if value is None:
        raise HTTPException(
            status_code=400,
            detail=f"Не передан файл «{field}» (ожидается поле multipart с именем {field})",
        )
    if isinstance(value, str) or not hasattr(value, "read"):
        raise HTTPException(
            status_code=400,
            detail=f"Поле «{field}» должно содержать файл CSV",
        )
    name = _safe_upload_name(value, field)
    data = await value.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Файл «{name}» превышает лимит {MAX_BYTES} байт",
        )
    return data, name


def create_app(db_path: str | Path | None = None, *, ai_enabled: bool | None = None,
               ask_fn=None) -> FastAPI:
    resolved_db_path = resolve_db_path(db_path)
    if ai_enabled is None:
        ai_enabled = os.environ.get("CATALOGGUARD_AI") == "1"

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_db(resolved_db_path)
        yield

    app = FastAPI(title="CatalogGuard", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.db_path = str(resolved_db_path)

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        translations = {
            "Not Found": "Ресурс не найден",
            "Method Not Allowed": "Метод не поддерживается",
            "There was an error parsing the body": "Не удалось разобрать тело запроса",
        }
        detail = translations.get(detail, detail)
        return JSONResponse(
            {"detail": detail},
            status_code=exc.status_code,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        return JSONResponse(
            {"detail": "Некорректный запрос"},
            status_code=422,
        )

    @app.get("/")
    async def index() -> FileResponse:
        index_path = STATIC_DIR / "index.html"
        if not index_path.is_file():
            raise HTTPException(
                status_code=404,
                detail="Файл интерфейса catalogguard/static/index.html ещё не создан",
            )
        return FileResponse(index_path)

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/api/config")
    def config() -> dict:
        return {"ai_enabled": ai_enabled, "model": ai.MODEL, "limit": ai.MAX_MATCHED}

    @app.post("/api/check")
    async def check(request: Request) -> dict:
        try:
            form = await request.form(max_files=2, max_fields=0)
        except StarletteHTTPException:
            raise HTTPException(
                status_code=400,
                detail="Не удалось разобрать тело запроса (ожидается multipart/form-data)",
            ) from None
        try:
            supplier_data, supplier_name = await _read_upload(form.get("supplier"), "supplier")
            cards_data, cards_name = await _read_upload(form.get("cards"), "cards")
        finally:
            await form.close()

        return await run_in_threadpool(
            check_and_save, supplier_data, cards_data, request,
            supplier_name, cards_name,
        )

    def check_and_save(
        supplier_data: bytes,
        cards_data: bytes,
        request: Request,
        supplier_name: str = "supplier.csv",
        cards_name: str = "cards.csv",
    ) -> dict:
        # A plain HTML form or an old client can only run the local rules.
        use_ai = request.headers.get("X-CatalogGuard-AI") == "1"
        if use_ai and not ai_enabled:
            raise HTTPException(409, "Облачная проверка отключена. Выберите «Только правила».")
        try:
            suppliers, cards = parse_pair(
                supplier_data, cards_data, supplier_name, cards_name
            )
        except CatalogGuardError as exc:
            raise HTTPException(400, str(exc)) from None
        report = build_report(suppliers, cards)
        if use_ai:
            try:
                report = ai.enrich(report, suppliers, cards, ask_fn=ask_fn or ai.ask)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
        return save_report(resolved_db_path, report)

    @app.post("/api/demo")
    def demo(request: Request) -> dict:
        supplier_path = DEMO_DIR / "supplier.csv"
        cards_path = DEMO_DIR / "cards.csv"
        try:
            supplier_data = supplier_path.read_bytes()
            cards_data = cards_path.read_bytes()
        except OSError as exc:
            raise HTTPException(
                status_code=500,
                detail=f"Не удалось прочитать файлы демонстрации: {exc.strerror or exc}",
            ) from None
        return check_and_save(supplier_data, cards_data, request)

    @app.get("/api/runs")
    def runs() -> list[dict]:
        return list_runs(resolved_db_path)

    def load_run(run_id: str) -> tuple[int, dict]:
        if not run_id.isascii() or not run_id.isdigit() or len(run_id) > 19:
            raise HTTPException(
                status_code=400,
                detail="Идентификатор запуска должен быть целым положительным числом",
            )
        number = int(run_id)
        if not 1 <= number <= 2**63 - 1:
            raise HTTPException(
                status_code=400,
                detail="Идентификатор запуска должен быть положительным числом",
            )
        report = get_run(resolved_db_path, number)
        if report is None:
            raise HTTPException(
                status_code=404,
                detail=f"Запуск с идентификатором {number} не найден",
            )
        return number, report

    @app.get("/api/runs/{run_id}")
    def run(run_id: str) -> dict:
        return load_run(run_id)[1]

    @app.get("/api/runs/{run_id}/xlsx")
    def run_xlsx(run_id: str) -> Response:
        number, report = load_run(run_id)
        try:
            payload = export_xlsx(report)
        except ValueError as exc:
            message = str(exc).strip() or "некорректные данные отчёта"
            raise HTTPException(
                status_code=422,
                detail=f"Не удалось сформировать Excel: {message}",
            ) from None
        return Response(
            content=payload,
            media_type=XLSX_MEDIA_TYPE,
            headers={
                "Content-Disposition": f'attachment; filename="CatalogGuard-{number}.xlsx"',
                "Cache-Control": "no-store",
            },
        )

    return app


app = create_app()


__all__ = ["app", "create_app", "resolve_db_path", "DEFAULT_DB_PATH"]
