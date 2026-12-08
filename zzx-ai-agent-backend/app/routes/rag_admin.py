"""管理员 RAG 文档接口，以及文件、MySQL、索引三者的一致性编排。"""
import hashlib
import os
import re
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path


from flask import Blueprint, current_app, jsonify, request
from pymysql.err import IntegrityError

from app.auth import admin_required
from app.utils.responses import api_error
from app.utils.rate_limit import admin_read_rate_limit, admin_write_rate_limit
from app.utils.validation import InputValidationError
from app.rag_import import ParseError, parse_document, validate_import_file
from app.rag_documents import (
    create_document,
    delete_document_record,
    document_path,
    get_document,
    list_all_chunk_ids,
    list_document_chunks,
    list_documents,
    mark_document_error,
    update_index_results,
)


rag_admin_bp = Blueprint("rag_admin", __name__, url_prefix="/api/admin/rag")
# 上传、删除和手动重建都会修改同一套文件与索引。同一进程内串行执行这些
# 操作，避免两个请求同时重建并互相覆盖；多进程部署仍需升级为分布式锁。
_mutation_lock = threading.Lock()

# One worker serializes index rebuilds. The upload request returns immediately
# with a job id; the frontend polls the job instead of holding a long request.
_index_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rag-index")
_index_jobs: dict[str, dict] = {}
_index_jobs_lock = threading.Lock()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _job_snapshot(job_id: str):
    with _index_jobs_lock:
        job = _index_jobs.get(job_id)
        return dict(job) if job else None


def _update_job(job_id: str, **fields):
    with _index_jobs_lock:
        job = _index_jobs.get(job_id)
        if job is not None:
            job.update(fields)


def _run_index_job(app, job_id: str, document_id: int) -> None:
    with app.app_context():
        _update_job(job_id, status="running", started_at=_utc_now())
        try:
            with _mutation_lock:
                # The document may have been deleted while queued.
                if get_document(document_id) is None:
                    _update_job(job_id, status="cancelled", finished_at=_utc_now())
                    return
                result = _refresh_index(force=True)
                status = _index_status()
            _update_job(
                job_id,
                status="succeeded",
                finished_at=_utc_now(),
                index=result,
                index_status=status,
            )
        except Exception as exc:  # noqa: BLE001 - job must report failure
            try:
                mark_document_error(document_id, exc)
            except Exception:
                current_app.logger.exception("RAG async job could not mark document failed")
            current_app.logger.exception("RAG async index job failed")
            _update_job(
                job_id,
                status="failed",
                finished_at=_utc_now(),
                error=f"{type(exc).__name__}: {exc}",
            )


def _submit_index_job(document_id: int) -> dict:
    job_id = uuid.uuid4().hex
    with _index_jobs_lock:
        _index_jobs[job_id] = {
            "job_id": job_id,
            "document_id": document_id,
            "status": "queued",
            "created_at": _utc_now(),
            "started_at": None,
            "finished_at": None,
            "error": None,
        }
    app = current_app._get_current_object()
    try:
        _index_executor.submit(_run_index_job, app, job_id, document_id)
    except Exception as exc:
        _update_job(job_id, status="failed", finished_at=_utc_now(), error=str(exc))
    return _job_snapshot(job_id)


def _generated_markdown_filename(source_filename: str) -> str:
    stem = Path(source_filename).stem
    safe = re.sub(r"[^\w\-.\u4e00-\u9fff ]+", "-", stem, flags=re.UNICODE).strip(" .-")
    return f"{(safe or 'document')}.md"


def _unique_markdown_filename(source_filename: str) -> str:
    base = _generated_markdown_filename(source_filename)
    candidate = base
    index = 1
    while document_path(candidate).exists():
        candidate = f"{Path(base).stem}-{index}.md"
        index += 1
    return candidate


def _ok(data=None, message="操作成功", status=200):
    return jsonify({"code": 0, "msg": message, "data": data}), status


def _error(message, status, error_code):
    return api_error(error_code, message, status)


def _serialize_document(row):
    if row is None:
        return None
    result = dict(row)
    for key in ("created_at", "updated_at"):
        value = result.get(key)
        if value is not None:
            result[key] = value.isoformat()
    return result


def _refresh_index(force=False):
    """先发布新的在线索引，再把该版本的切片结果同步到 MySQL。"""
    from app.llm.rag import rebuild_engine

    result = rebuild_engine(force=force)
    update_index_results(result["chunk_counts"])
    return result


def _restore_index_after_rollback():
    """文件操作回滚后，尽力让已初始化的在线索引重新匹配磁盘内容。"""
    try:
        from app.llm.rag import rebuild_initialized_engine

        result = rebuild_initialized_engine()
        if result is not None:
            update_index_results(result["chunk_counts"])
    except Exception:
        current_app.logger.exception("RAG index rollback refresh failed")


def _index_status():
    """
    汇总源文件、manifest、Chroma 和 MySQL 四层一致性状态。

    inspect_index_status 已比较源文件签名与 Chroma 向量 ID；这里再比较 MySQL
    chunk_id。只有三侧切片 ID 集合都一致，管理页面才显示 UP_TO_DATE。
    """
    from app.llm.rag import inspect_index_status

    result = inspect_index_status(
        current_app.config["RAG_DOCUMENTS_DIR"],
        current_app.config["RAG_CHROMA_DIR"],
    )
    # expected_ids 由当前磁盘文件按当前切片规则重新计算，是本次核对的基准。
    expected_ids = set(result.pop("expected_chunk_ids", []))
    database_ids = list_all_chunk_ids()
    result["database_chunk_count"] = len(database_ids)
    if result["up_to_date"] and database_ids != expected_ids:
        result.update({
            "up_to_date": False,
            "reason": "数据库切片与源文档不一致",
            "reason_code": "DATABASE_MISMATCH",
        })
    return result


@rag_admin_bp.get("/documents")
@admin_required
@admin_read_rate_limit
def documents():
    rows = [_serialize_document(row) for row in list_documents()]
    return _ok({
        "documents": rows,
        "document_count": len(rows),
        "chunk_count": sum(row["chunk_count"] for row in rows),
    })


@rag_admin_bp.get("/index-status")
@admin_required
@admin_read_rate_limit
def index_status():
    return _ok(_index_status())


@rag_admin_bp.get("/documents/<int:document_id>")
@admin_required
@admin_read_rate_limit
def document_detail(document_id):
    row = get_document(document_id)
    if row is None:
        return _error("文档不存在", 404, "RAG_DOCUMENT_NOT_FOUND")
    path = document_path(row["filename"])
    if not path.is_file():
        return _error("文档文件不存在", 404, "RAG_FILE_NOT_FOUND")
    from app.llm.rag import parse_markdown_document

    raw_content = path.read_text(encoding="utf-8")
    file_metadata, body = parse_markdown_document(raw_content)
    payload = _serialize_document(row)
    payload["document_metadata"] = file_metadata
    payload["content"] = body
    return _ok(payload)


@rag_admin_bp.get("/documents/<int:document_id>/chunks")
@admin_required
@admin_read_rate_limit
def document_chunks(document_id):
    row = get_document(document_id)
    if row is None:
        return _error("文档不存在", 404, "RAG_DOCUMENT_NOT_FOUND")
    data = [_serialize_document(chunk) for chunk in list_document_chunks(document_id)]
    return _ok({"document_id": document_id, "chunks": data, "count": len(data)})


@rag_admin_bp.get("/index-jobs/<job_id>")
@admin_required
@admin_read_rate_limit
def index_job(job_id):
    job = _job_snapshot(job_id)
    if job is None:
        return _error("索引任务不存在", 404, "RAG_INDEX_JOB_NOT_FOUND")
    return _ok(job)


@rag_admin_bp.post("/documents")
@admin_required
@admin_write_rate_limit
def upload_document():
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        return _error("请选择要导入的文件", 400, "RAG_FILE_REQUIRED")

    max_bytes = current_app.config["RAG_MAX_FILE_SIZE_BYTES"]
    content = uploaded.stream.read(max_bytes + 1)
    if len(content) > max_bytes:
        return _error("文件大小超过限制", 413, "RAG_FILE_TOO_LARGE")
    try:
        validate_import_file(uploaded.filename, uploaded.mimetype, content)
        parsed = parse_document(uploaded.filename, content)
    except InputValidationError as exc:
        status = 415 if exc.code == "RAG_FILE_MIME_INVALID" else 400
        return api_error(exc.code, exc.message, status, exc.details)
    except ParseError as exc:
        status = 415 if exc.code == "RAG_FILE_TYPE_UNSUPPORTED" else 422
        return _error(str(exc), status, exc.code)
    except Exception:
        current_app.logger.exception("RAG import parser failed")
        return _error("文件解析失败", 422, "RAG_PARSE_FAILED")

    markdown_bytes = parsed.markdown.encode("utf-8")
    if not markdown_bytes.strip():
        return _error("文件没有可导入的正文", 422, "RAG_PARSE_EMPTY")
    source_metadata = {
        "source_type": parsed.source_type,
        "source_filename": parsed.source_filename,
        "source_sha256": hashlib.sha256(content).hexdigest(),
        "source_file_size": len(content),
        "parser_name": parsed.parser_name,
        "parser_version": parsed.parser_version,
    }

    # Parsing and validation happen before the mutation lock. The lock only
    # protects the file/DB/index transitions.
    with _mutation_lock:
        filename = _unique_markdown_filename(uploaded.filename)
        path = document_path(filename)
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.uploading")
        document_id = None
        try:
            temporary.write_bytes(markdown_bytes)
            os.replace(temporary, path)
            document_id = create_document(
                filename,
                markdown_bytes,
                request.current_user["user_id"],
                source_metadata=source_metadata,
                warnings=parsed.warnings,
            )
            if current_app.config.get("RAG_INDEX_ASYNC", True):
                job = _submit_index_job(document_id)
                row = _serialize_document(get_document(document_id))
                return _ok(
                    {"document": row, "index_job": job},
                    "文件已导入，索引正在后台构建",
                    202,
                )
            index_result = _refresh_index()
        except IntegrityError:
            path.unlink(missing_ok=True)
            temporary.unlink(missing_ok=True)
            return _error("同名文档已存在", 409, "RAG_DOCUMENT_EXISTS")
        except Exception as exc:
            temporary.unlink(missing_ok=True)
            path.unlink(missing_ok=True)
            if document_id is not None:
                try:
                    mark_document_error(document_id, exc)
                    delete_document_record(document_id)
                except Exception:
                    current_app.logger.exception("RAG upload database rollback failed")
            _restore_index_after_rollback()
            current_app.logger.exception("RAG document upload failed")
            return _error("文档导入失败，上传已回滚", 500, "RAG_REBUILD_FAILED")

    row = _serialize_document(get_document(document_id))
    return _ok(
        {"document": row, "index": index_result},
        "文档上传并完成索引刷新",
        201,
    )


@rag_admin_bp.delete("/documents/<int:document_id>")
@admin_required
@admin_write_rate_limit
def delete_document(document_id):
    row = get_document(document_id)
    if row is None:
        return _error("文档不存在", 404, "RAG_DOCUMENT_NOT_FOUND")

    with _mutation_lock:
        path = document_path(row["filename"])
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.deleting")
        try:
            # 先把正式文件改名为临时文件，相当于可恢复的逻辑删除。索引会按
            # “文件已不存在”的目录快照重建，成功后才删除 MySQL 台账和临时文件。
            if path.exists():
                os.replace(path, temporary)
            index_result = _refresh_index()
            delete_document_record(document_id)
        except Exception:
            # 索引构建失败时把文件恢复原名，并恢复旧目录对应的在线索引。
            if temporary.exists():
                os.replace(temporary, path)
            _restore_index_after_rollback()
            current_app.logger.exception("RAG document delete failed")
            return _error("文档索引构建失败，删除已回滚", 500, "RAG_REBUILD_FAILED")
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            current_app.logger.warning("Could not remove staged RAG file %s", temporary)

    return _ok({"document_id": document_id, "index": index_result}, "文档已删除并刷新索引")


@rag_admin_bp.post("/rebuild")
@admin_required
@admin_write_rate_limit
def rebuild_index():
    """仅在四层一致性检查发现变化时执行手动全量重建。"""
    with _mutation_lock:
        try:
            # 先检查可避免用户重复点击时反复计算 Embedding。before 同时保留
            # 具体 reason_code，重建响应可说明本次为何需要执行。
            before = _index_status()
            if before["up_to_date"]:
                return _ok(
                    {"rebuilt": False, "status": before},
                    "当前索引已经是最新，无需重建",
                )
            result = _refresh_index(force=True)
            # 重建后再次核对，而不是仅凭 rebuild 没抛异常就宣称索引可用。
            after = _index_status()
        except Exception:
            current_app.logger.exception("Manual RAG index rebuild failed")
            return _error("索引重建失败", 500, "RAG_REBUILD_FAILED")
    return _ok(
        {"rebuilt": True, "before": before, "index": result, "status": after},
        "检测到索引变化，已完成重建",
    )
