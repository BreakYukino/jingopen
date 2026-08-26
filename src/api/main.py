import json
import os
import subprocess
import threading
from threading import Lock

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from src.api.schemas import (
    AdminArchiveReviewApplyRequest,
    AdminArchiveReviewRequest,
    AdminArchiveReviewUpdateRequest,
    AdminDialogueIterationRecordRequest,
    AdminDialogueIterationRecordResponse,
    AdminDialogueIterationStatusResponse,
    AdminPersonaDocsResponse,
    AdminRuntimeRestoreRequest,
    AdminSessionArchiveResponse,
    AdminSessionRequest,
    ApiKeyRequest,
    ChatRequest,
    ChatResponse,
    MemoryListResponse,
    MemorySystemResponse,
    RelationshipStateResponse,
    SessionEndRequest,
    SessionEndResponse,
    SpeechRequest,
)
from src.api.security import (
    ADMIN_COOKIE_NAME,
    AUTHENTICATED_SESSION_SECONDS,
    PUBLIC_V1_PATHS,
    create_session_token,
    has_allowed_host_header,
    is_admin_authenticated,
    is_loopback_client,
    load_admin_token,
    verify_admin_token,
)
from src.services.admin.dashboard import AdminDashboardService
from src.services.admin.runtime_backup import RuntimeBackupError, RuntimeBackupService
from src.services.generation.generator import (
    OpenAICompatibleReplyGenerator,
    TimeContext,
    opening_greeting_for_period,
)
from src.services.ingestion.service import ChatService
from src.services.review.archive_review_analyzer import (
    ArchiveReviewAnalysisError,
    ArchiveReviewAnalyzer,
)
from src.services.review.archive_review_service import ArchiveReviewService
from src.services.speech.gptsovits import (
    GPTSoVITSSpeechService,
    SpeechBusyError,
    SpeechNotConfiguredError,
    SpeechUnavailableError,
)
from src.storage.relational.archive_review_case_repo import ArchiveReviewCaseRepository
from src.storage.relational.dynamic_persona_repo import DynamicPersonaRepository
from src.storage.relational.generation_event_repo import GenerationEventRepository
from src.storage.relational.jsonl_memory_repo import JsonlMemoryRepository
from src.storage.relational.retrieval_event_repo import RetrievalEventRepository
from src.storage.relational.speech_event_repo import SpeechEventRepository
from src.utils.settings import (
    LLMSettings,
    SpeechSettings,
    load_llm_settings,
    load_speech_settings,
    save_api_key,
    save_base_url,
    save_model,
)

app = FastAPI(title="RAG Companion API", version="0.1.0")


class SessionRequestGate:
    def __init__(self) -> None:
        self._lock = Lock()
        self._active: set[tuple[str, str]] = set()
        self._maintenance = False

    def acquire(self, user_id: str, session_id: str) -> bool:
        key = (user_id, session_id)
        with self._lock:
            if self._maintenance or key in self._active:
                return False
            self._active.add(key)
            return True

    def release(self, user_id: str, session_id: str) -> None:
        with self._lock:
            self._active.discard((user_id, session_id))

    def begin_maintenance(self) -> bool:
        with self._lock:
            if self._maintenance or self._active:
                return False
            self._maintenance = True
            return True

    def end_maintenance(self) -> None:
        with self._lock:
            self._maintenance = False


chat_request_gate = SessionRequestGate()


@app.middleware("http")
async def enforce_local_authenticated_access(request: Request, call_next):
    if not is_loopback_client(request):
        return JSONResponse(status_code=403, content={"detail": "Local access only"})
    if not has_allowed_host_header(request):
        return JSONResponse(status_code=400, content={"detail": "Invalid host header"})
    if request.url.path.startswith("/v1/") and request.url.path not in PUBLIC_V1_PATHS:
        if load_admin_token() is None:
            return JSONResponse(
                status_code=503,
                content={"detail": "Admin token is not configured. Start the app with scripts/start_live2d.ps1."},
            )
        if not is_admin_authenticated(request):
            return JSONResponse(status_code=401, content={"detail": "Admin authentication required"})
    return await call_next(request)


@app.middleware("http")
async def disable_browser_cache_for_local_assets(request, call_next):
    response = await call_next(request)
    if request.url.path in {"/", "/admin"} or request.url.path.startswith("/web/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def load_enabled_llm_settings() -> LLMSettings:
    settings = load_llm_settings()
    if settings.api_key:
        return LLMSettings(
            enabled=True,
            api_key=settings.api_key,
            api_key_source=settings.api_key_source,
            base_url=settings.base_url,
            model=settings.model,
            timeout_seconds=settings.timeout_seconds,
        )
    return settings


def refresh_generator() -> None:
    chat_service.generator = OpenAICompatibleReplyGenerator(load_enabled_llm_settings(), expose_errors=False)


dynamic_persona_repo = DynamicPersonaRepository()
review_case_repo = ArchiveReviewCaseRepository()
generation_event_repo = GenerationEventRepository("data/processed/generation_events.jsonl")
speech_event_repo = SpeechEventRepository("data/processed/speech_events.jsonl")
runtime_backup_service = RuntimeBackupService()
chat_service = ChatService(
    repo=JsonlMemoryRepository("data/processed/web_memories.jsonl"),
    generator=OpenAICompatibleReplyGenerator(load_enabled_llm_settings(), expose_errors=False),
    retrieval_event_repo=RetrievalEventRepository("data/processed/memory_access_events.jsonl"),
    dynamic_persona_repo=dynamic_persona_repo,
    generation_event_repo=generation_event_repo,
)


def build_speech_service() -> GPTSoVITSSpeechService:
    try:
        return GPTSoVITSSpeechService(load_speech_settings(), event_sink=speech_event_repo.record)
    except (OSError, TypeError, ValueError) as exc:
        service = GPTSoVITSSpeechService(
            SpeechSettings(
                enabled=False,
                base_url="http://127.0.0.1:9880",
                ref_audio_path=None,
                prompt_text="",
                text_lang="zh",
                prompt_lang="zh",
                sample_rate=32000,
                timeout_seconds=120.0,
                fragment_interval=0.15,
            ),
            event_sink=speech_event_repo.record,
        )
        service.last_error = f"Invalid voice configuration: {type(exc).__name__}"
        return service


speech_service = build_speech_service()
admin_service = AdminDashboardService(
    dynamic_persona_repo=dynamic_persona_repo,
    review_case_repo=review_case_repo,
)
archive_review_service = ArchiveReviewService(
    ordinary_memory_repo=chat_service.repo,
    relationship_memory_repo=chat_service.relationship_memory_repo,
    relationship_state_repo=chat_service.affinity_repo,
    dynamic_persona_repo=dynamic_persona_repo,
    analyzer=ArchiveReviewAnalyzer(load_enabled_llm_settings),
    case_repo=review_case_repo,
    invalidate_user=chat_service.retrieval_pipeline.retriever.invalidate,
)
app.mount("/web", StaticFiles(directory="frontend/web"), name="web")


@app.get("/", include_in_schema=False)
def live2d_app() -> FileResponse:
    return FileResponse("frontend/web/index.html")


@app.get("/admin", include_in_schema=False)
def admin_app() -> FileResponse:
    return FileResponse("frontend/web/admin.html")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/auth/status")
def auth_status(request: Request) -> dict[str, bool]:
    return {
        "configured": load_admin_token() is not None,
        "authenticated": is_admin_authenticated(request),
    }


@app.post("/v1/auth/session")
def create_admin_session(req: AdminSessionRequest, response: Response) -> dict[str, bool]:
    expected = load_admin_token()
    if expected is None:
        raise HTTPException(status_code=503, detail="Admin token is not configured")
    if not verify_admin_token(req.token.get_secret_value()):
        raise HTTPException(status_code=401, detail="Invalid admin token")
    response.set_cookie(
        key=ADMIN_COOKIE_NAME,
        value=create_session_token(),
        max_age=AUTHENTICATED_SESSION_SECONDS,
        httponly=True,
        samesite="strict",
        secure=False,
        path="/",
    )
    return {"authenticated": True}


@app.post("/v1/auth/logout")
def logout_admin_session(response: Response) -> dict[str, bool]:
    response.delete_cookie(ADMIN_COOKIE_NAME, path="/")
    return {"authenticated": False}


@app.get("/v1/status")
def runtime_status() -> dict[str, object]:
    settings = load_llm_settings()
    generator = chat_service.generator
    llm_status = {
        "key_detected": bool(settings.api_key),
        "key_source": settings.api_key_source,
        "base_url": settings.base_url,
        "model": settings.model,
        "enabled": settings.enabled or bool(settings.api_key),
        "last_success": None,
        "last_error": None,
    }
    if isinstance(generator, OpenAICompatibleReplyGenerator):
        llm_status["last_success"] = generator.last_success
        llm_status["last_error"] = generator.last_error
    return {
        "status": "ok",
        "llm": llm_status,
        "embedding": chat_service.retrieval_pipeline.retriever.embedding_status,
        "speech": {
            **speech_service.status,
            "chunking": {
                "min_chars": speech_service.settings.min_chunk_chars,
                "soft_chars": speech_service.settings.soft_chunk_chars,
                "hard_chars": speech_service.settings.hard_chunk_chars,
            },
        },
        "memory_store": "data/processed/web_memories.jsonl",
    }


@app.get("/v1/opening-greeting")
def opening_greeting() -> dict[str, str]:
    time_context = TimeContext.now()
    return {
        "timezone": time_context.timezone,
        "iso_datetime": time_context.iso_datetime,
        "date": time_context.date,
        "weekday": time_context.weekday,
        "period": time_context.period,
        "greeting": opening_greeting_for_period(time_context.period),
    }


@app.post("/v1/config/api-key")
def configure_api_key(req: ApiKeyRequest) -> dict[str, object]:
    save_api_key(req.api_key.get_secret_value())
    if req.model:
        save_model(req.model)
    if req.base_url:
        save_base_url(req.base_url)
    refresh_generator()
    settings = load_llm_settings()
    return {
        "status": "ok",
        "key_detected": bool(settings.api_key),
        "key_source": settings.api_key_source,
        "base_url": settings.base_url,
        "model": settings.model,
    }


@app.post("/v1/chat", response_model=ChatResponse)
def chat(req: ChatRequest) -> ChatResponse:
    if not chat_request_gate.acquire(req.user_id, req.session_id):
        raise HTTPException(status_code=409, detail="This session already has an active chat request")
    try:
        return chat_service.handle_chat(req)
    finally:
        chat_request_gate.release(req.user_id, req.session_id)


@app.post("/v1/chat/stream")
def stream_chat(req: ChatRequest) -> StreamingResponse:
    if not chat_request_gate.acquire(req.user_id, req.session_id):
        raise HTTPException(status_code=409, detail="This session already has an active chat request")

    def event_stream():
        try:
            for event in chat_service.stream_chat(req):
                if event.kind == "delta":
                    yield _sse_event("delta", {"text": event.delta})
                elif event.response is not None:
                    yield _sse_event("done", event.response.model_dump(mode="json"))
        except GeneratorExit:
            raise
        except Exception:
            yield _sse_event("error", {"message": "生成中断，请重试"})
        finally:
            chat_request_gate.release(req.user_id, req.session_id)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/v1/speech/stream")
def stream_speech(req: SpeechRequest) -> StreamingResponse:
    try:
        speech_stream = speech_service.open_stream(req.text, req.turn_id, req.attempt)
    except SpeechNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except SpeechBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except SpeechUnavailableError as exc:
        raise HTTPException(status_code=502, detail="GPT-SoVITS speech service is unavailable") from exc

    def audio_stream():
        try:
            yield from speech_stream.iter_bytes()
        finally:
            speech_stream.close()

    return StreamingResponse(
        audio_stream(),
        media_type="application/octet-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
            "X-Audio-Format": speech_stream.audio_format,
            "X-Audio-Sample-Rate": str(speech_stream.sample_rate),
            "X-Audio-Channels": "1",
            "X-Turn-ID": req.turn_id or "",
            "X-Upstream-Request-ID": speech_stream.upstream_request_id or "",
        },
    )


def _sse_event(event: str, data: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n\n"


@app.post("/v1/session/end", response_model=SessionEndResponse)
def end_session(req: SessionEndRequest) -> SessionEndResponse:
    result = chat_service.end_session(
        req.user_id,
        req.session_id,
        reason=req.reason,
        transcript=req.transcript,
    )
    if req.shutdown_server:
        schedule_server_shutdown()
    return SessionEndResponse(**result)


def schedule_server_shutdown(delay_seconds: float = 0.5) -> None:
    if os.getenv("AIMEMORY_ALLOW_SERVER_SHUTDOWN") != "1":
        return
    timer = threading.Timer(delay_seconds, _shutdown_server_process)
    timer.daemon = True
    timer.start()


def _shutdown_server_process() -> None:
    target_pid = os.getpid()
    if os.name == "nt" and os.getenv("AIMEMORY_UVICORN_RELOAD") == "1":
        target_pid = os.getppid()
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(target_pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return
    os.kill(os.getpid(), 15)


@app.get("/v1/memories/{user_id}", response_model=MemoryListResponse)
def list_memories(user_id: str) -> MemoryListResponse:
    return chat_service.list_memories(user_id)


@app.get("/v1/memory-systems/{user_id}", response_model=MemorySystemResponse)
def list_memory_systems(user_id: str) -> MemorySystemResponse:
    return chat_service.list_memory_systems(user_id)


@app.get("/v1/relationship-state/{user_id}", response_model=RelationshipStateResponse)
def get_relationship_state(user_id: str) -> RelationshipStateResponse:
    return chat_service.get_affinity_display(user_id)


@app.get("/v1/affinity/{user_id}", response_model=RelationshipStateResponse)
def get_affinity(user_id: str) -> RelationshipStateResponse:
    return chat_service.get_affinity_display(user_id)


@app.get("/v1/admin/dialogue-iteration-status", response_model=AdminDialogueIterationStatusResponse)
def admin_dialogue_iteration_status(user_id: str = "live2d_user") -> AdminDialogueIterationStatusResponse:
    return AdminDialogueIterationStatusResponse(**admin_service.dialogue_iteration_status(user_id=user_id))


@app.get("/v1/admin/generation-metrics")
def admin_generation_metrics(limit: int = 100) -> dict[str, object]:
    return generation_event_repo.summary(max(1, min(limit, 500)))


@app.get("/v1/admin/speech-metrics")
def admin_speech_metrics(limit: int = 100) -> dict[str, object]:
    return speech_event_repo.summary(max(1, min(limit, 500)))


@app.get("/v1/admin/runtime-backups")
def admin_runtime_backups() -> dict[str, object]:
    return {"backups": runtime_backup_service.list_backups()}


@app.post("/v1/admin/runtime-backups")
def admin_create_runtime_backup() -> dict[str, object]:
    if not chat_request_gate.begin_maintenance():
        raise HTTPException(status_code=409, detail="聊天请求进行中，暂时不能备份")
    try:
        return runtime_backup_service.create_backup()
    finally:
        chat_request_gate.end_maintenance()


@app.get("/v1/admin/runtime-backups/validate/{backup_name}")
def admin_validate_runtime_backup(backup_name: str) -> dict[str, object]:
    try:
        manifest = runtime_backup_service.validate(backup_name)
    except RuntimeBackupError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"valid": True, "backup_name": backup_name, "manifest": manifest}


@app.get("/v1/admin/runtime-backups/download/{backup_name}")
def admin_download_runtime_backup(backup_name: str) -> FileResponse:
    try:
        path = runtime_backup_service.resolve_backup(backup_name)
    except RuntimeBackupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(path, media_type="application/zip", filename=path.name)


@app.post("/v1/admin/runtime-backups/restore")
def admin_restore_runtime_backup(req: AdminRuntimeRestoreRequest) -> dict[str, object]:
    if not req.confirmed:
        raise HTTPException(status_code=400, detail="恢复操作需要明确确认")
    if not chat_request_gate.begin_maintenance():
        raise HTTPException(status_code=409, detail="聊天请求进行中，暂时不能恢复")
    try:
        result = runtime_backup_service.restore(req.backup_name)
    except RuntimeBackupError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        chat_request_gate.end_maintenance()
    schedule_server_shutdown(delay_seconds=1.0)
    return result


@app.get("/v1/admin/session-archive", response_model=AdminSessionArchiveResponse)
def admin_session_archive(user_id: str, session_id: str) -> AdminSessionArchiveResponse:
    archive = admin_service.session_archive(user_id=user_id, session_id=session_id)
    if archive is None:
        raise HTTPException(status_code=404, detail="Session archive not found")
    return AdminSessionArchiveResponse(**archive)


@app.post("/v1/admin/dialogue-iteration-record", response_model=AdminDialogueIterationRecordResponse)
def admin_dialogue_iteration_record(
    req: AdminDialogueIterationRecordRequest,
) -> AdminDialogueIterationRecordResponse:
    result = admin_service.record_dialogue_iteration(
        user_id=req.user_id,
        session_id=req.session_id,
        status=req.status,
        archive_path=req.archive_path,
        notes=req.notes,
    )
    return AdminDialogueIterationRecordResponse(**result)


@app.get("/v1/admin/archive-review-case")
def admin_archive_review_case(user_id: str, session_id: str) -> dict[str, object]:
    case = archive_review_service.get_case(user_id, session_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Archive review case not found")
    return case


@app.post("/v1/admin/archive-review/analyze")
def admin_archive_review_analyze(req: AdminArchiveReviewRequest) -> dict[str, object]:
    try:
        return archive_review_service.analyze(req.user_id, req.session_id)
    except ArchiveReviewAnalysisError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/v1/admin/archive-review-case")
def admin_archive_review_update(req: AdminArchiveReviewUpdateRequest) -> dict[str, object]:
    try:
        return archive_review_service.update_draft(
            req.user_id,
            req.session_id,
            req.summary,
            [action.model_dump() for action in req.actions],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/v1/admin/archive-review/apply")
def admin_archive_review_apply(req: AdminArchiveReviewApplyRequest) -> dict[str, object]:
    try:
        return archive_review_service.apply(
            req.user_id,
            req.session_id,
            req.approved_action_ids,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/v1/admin/persona-docs", response_model=AdminPersonaDocsResponse)
def admin_persona_docs() -> AdminPersonaDocsResponse:
    return AdminPersonaDocsResponse(documents=admin_service.persona_docs())


@app.delete("/v1/memories/{user_id}/{memory_id}")
def delete_memory(user_id: str, memory_id: str) -> dict[str, object]:
    deleted = chat_service.delete_memory(user_id, memory_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Memory not found")
    return {"status": "ok", "deleted": True, "memory_id": memory_id}


@app.delete("/v1/memories/{user_id}")
def clear_memories(user_id: str) -> dict[str, object]:
    deleted_count = chat_service.clear_memories(user_id)
    return {"status": "ok", "deleted_count": deleted_count}
