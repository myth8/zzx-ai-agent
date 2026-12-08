"""
RAG 原始文件与 MySQL 管理副本。

documents 目录中的 Markdown 是原始内容来源；rag_documents 保存文档台账，
rag_document_chunks 保存可查看、可审计的切片快照。Chroma/BM25 属于可重建
索引，不替代原始文件和关系型管理数据。
"""
import hashlib
import json
import re
import unicodedata
from pathlib import Path

from flask import current_app

from app.auth import get_db


_SAFE_FILENAME = re.compile(r"^[\w\-.\u4e00-\u9fff ]+$", re.UNICODE)


def get_documents_dir() -> Path:
    path = Path(current_app.config["RAG_DOCUMENTS_DIR"]).resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def normalize_markdown_filename(filename: str) -> str:
    """Return a safe, normalized Markdown filename or raise ValueError."""
    name = unicodedata.normalize("NFC", str(filename or "").strip())
    if not name or name != Path(name).name or "/" in name or "\\" in name:
        raise ValueError("文件名无效")
    if name.startswith(".") or Path(name).suffix.lower() != ".md":
        raise ValueError("仅支持 .md 格式的 Markdown 文件")
    if len(name) > 255 or not _SAFE_FILENAME.fullmatch(name):
        raise ValueError("文件名只能包含中英文、数字、空格、点、横线和下划线")
    return name


def document_path(filename: str) -> Path:
    """返回 documents 目录内的安全绝对路径，拒绝任何目录穿越。"""
    name = normalize_markdown_filename(filename)
    root = get_documents_dir()
    path = (root / name).resolve()
    if path.parent != root:
        raise ValueError("文件路径无效")
    return path


def content_sha256(content: bytes) -> str:
    """计算单个原始文件的内容指纹，写入 rag_documents.sha256。"""
    return hashlib.sha256(content).hexdigest()


def _metadata_snapshot(path: Path):
    """
    根据磁盘文件生成文档元数据和关系型切片快照。

    这里直接复用在线索引的解析/切分函数，保证管理页面看到的切片与写入
    Chroma、BM25 的切片规则完全相同，避免维护两套切分逻辑。
    """
    from app.llm.rag import parse_markdown_document, split_markdown_file

    raw_text = path.read_text(encoding="utf-8")
    document_metadata, _ = parse_markdown_document(raw_text)
    chunks = split_markdown_file(path)
    return document_metadata, chunks


def _decode_json_fields(row):
    if row is None:
        return None
    result = dict(row)
    for field, default in (
        ("document_metadata", {}),
        ("metadata", {}),
        ("conversion_warnings", []),
    ):
        if field not in result:
            continue
        value = result.get(field)
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except (TypeError, ValueError):
                value = default
        result[field] = value if value is not None else default
    return result


def _replace_document_chunks(cur, document_id, chunks):
    """
    在当前数据库事务中整体替换一份文档的切片快照。

    调用方负责 commit/rollback，因此“先删旧切片、再插入新切片”对外是原子
    操作。vector_id 使用相同 chunk_id，方便直接核对 MySQL 与 Chroma ID。
    """
    cur.execute(
        "DELETE FROM rag_document_chunks WHERE document_id=%s",
        (document_id,),
    )
    for chunk in chunks:
        metadata = dict(chunk.metadata)
        chunk_id = metadata["chunk_id"]
        cur.execute(
            "INSERT INTO rag_document_chunks "
            "(document_id, chunk_id, chunk_index, content, content_sha256, "
            "char_count, section_title, metadata, vector_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                document_id,
                chunk_id,
                metadata["chunk_index"],
                chunk.page_content,
                metadata["content_sha256"],
                metadata["char_count"],
                metadata.get("section_title"),
                json.dumps(metadata, ensure_ascii=False),
                chunk_id,
            ),
        )


def init_rag_tables():
    """Deprecated compatibility hook; schema changes are Alembic migrations."""
    from app.db_schema import verify_database_schema
    verify_database_schema()
    sync_document_catalog()


def sync_document_catalog():
    """
    以 documents 目录为准，同步文档台账和关系型切片快照。

    文件存在则 upsert 文档并重建其切片；数据库中存在但磁盘已不存在的记录
    会被删除，外键随之级联删除切片。该函数同步的是管理数据，不负责生成
    Chroma 向量，向量生命周期由 RAGEngine 管理。
    """
    files = {}
    paths = sorted(
        path for path in get_documents_dir().iterdir()
        if path.is_file() and path.suffix.lower() == ".md"
    )
    for path in paths:
        content = path.read_bytes()
        document_metadata, chunks = _metadata_snapshot(path)
        files[path.name] = (
            len(content),
            # 每份文件自己的 SHA-256 用于展示和审计；它与 rag.py 中覆盖整个
            # documents 目录的 source_signature 作用不同。
            content_sha256(content),
            document_metadata,
            chunks,
        )

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, filename FROM rag_documents")
            rows = cur.fetchall()
            known = {row["filename"]: row["id"] for row in rows}

            for filename, (
                file_size, digest, document_metadata, chunks
            ) in files.items():
                display_name = document_metadata.get("title") or Path(filename).stem
                cur.execute(
                    "INSERT INTO rag_documents "
                    "(filename, display_name, file_size, sha256, chunk_count, "
                    "document_metadata, status) "
                    "VALUES (%s, %s, %s, %s, %s, %s, 'ready') "
                    "ON DUPLICATE KEY UPDATE file_size=VALUES(file_size), "
                    "sha256=VALUES(sha256), chunk_count=VALUES(chunk_count), "
                    "document_metadata=VALUES(document_metadata), "
                    "display_name=VALUES(display_name)",
                    (
                        filename,
                        str(display_name)[:255],
                        file_size,
                        digest,
                        len(chunks),
                        json.dumps(document_metadata, ensure_ascii=False),
                    ),
                )
                cur.execute(
                    "SELECT id FROM rag_documents WHERE filename=%s",
                    (filename,),
                )
                document_id = cur.fetchone()["id"]
                _replace_document_chunks(cur, document_id, chunks)

            # 磁盘是原始内容来源，已从磁盘删除的文件不应继续留在管理台账。
            missing = set(known) - set(files)
            for filename in missing:
                cur.execute(
                    "DELETE FROM rag_documents WHERE filename=%s",
                    (filename,),
                )
        conn.commit()
    finally:
        conn.close()


def list_documents():
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT d.id, d.filename, d.display_name, d.file_size, "
                "d.sha256, d.chunk_count, d.document_metadata, "
                "d.source_type, d.source_filename, d.source_sha256, d.source_file_size, "
                "d.parser_name, d.parser_version, d.conversion_warnings, "
                "d.status, d.last_error, "
                "d.uploaded_by, d.created_at, d.updated_at, u.nickname AS uploader_name "
                "FROM rag_documents d LEFT JOIN users u ON u.id=d.uploaded_by "
                "ORDER BY d.updated_at DESC, d.id DESC"
            )
            return [_decode_json_fields(row) for row in cur.fetchall()]
    finally:
        conn.close()


def get_document(document_id):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT d.id, d.filename, d.display_name, d.file_size, "
                "d.sha256, d.chunk_count, d.document_metadata, "
                "d.source_type, d.source_filename, d.source_sha256, d.source_file_size, "
                "d.parser_name, d.parser_version, d.conversion_warnings, "
                "d.status, d.last_error, "
                "d.uploaded_by, d.created_at, d.updated_at, u.nickname AS uploader_name "
                "FROM rag_documents d LEFT JOIN users u ON u.id=d.uploaded_by "
                "WHERE d.id=%s",
                (document_id,),
            )
            return _decode_json_fields(cur.fetchone())
    finally:
        conn.close()


def create_document(filename, content, uploaded_by, source_metadata=None, warnings=None):
    """写入新文档台账和切片快照；向量索引由上层接口随后刷新。"""
    from app.llm.rag import parse_markdown_document, split_markdown_text

    source = source_metadata or {}
    text = content.decode("utf-8")
    document_metadata, _ = parse_markdown_document(text)
    chunks = split_markdown_text(text, filename)
    display_name = document_metadata.get("title") or Path(filename).stem
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO rag_documents "
                "(filename, display_name, file_size, sha256, chunk_count, "
                "document_metadata, source_type, source_filename, source_sha256, "
                "source_file_size, parser_name, parser_version, conversion_warnings, "
                "status, uploaded_by) "
                # 此时只完成原文件/关系数据，Chroma 尚未重建，所以先标记
                # indexing；索引刷新成功后由 update_index_results 改为 ready。
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'indexing', %s)",
                (
                    filename,
                    str(display_name)[:255],
                    len(content),
                    content_sha256(content),
                    len(chunks),
                    json.dumps(document_metadata, ensure_ascii=False),
                    source.get("source_type") or "markdown",
                    source.get("source_filename") or filename,
                    source.get("source_sha256"),
                    int(source.get("source_file_size") or 0),
                    source.get("parser_name"),
                    source.get("parser_version"),
                    json.dumps(warnings or [], ensure_ascii=False),
                    uploaded_by,
                ),
            )
            document_id = cur.lastrowid
            _replace_document_chunks(cur, document_id, chunks)
        conn.commit()
        return document_id
    finally:
        conn.close()


def delete_document_record(document_id):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM rag_documents WHERE id=%s", (document_id,))
            deleted = cur.rowcount
        conn.commit()
        return deleted > 0
    finally:
        conn.close()


def list_document_chunks(document_id):
    """Return stored chunks in document order; content is not regenerated per request."""
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, document_id, chunk_id, chunk_index AS `index`, content, "
                "content_sha256, char_count, section_title, metadata, vector_id, "
                "created_at, updated_at FROM rag_document_chunks "
                "WHERE document_id=%s ORDER BY chunk_index ASC",
                (document_id,),
            )
            return [_decode_json_fields(row) for row in cur.fetchall()]
    finally:
        conn.close()


def list_all_chunk_ids():
    """Return all relational chunk IDs for index consistency checks."""
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT chunk_id FROM rag_document_chunks")
            return {row["chunk_id"] for row in cur.fetchall()}
    finally:
        conn.close()


def update_index_results(chunk_counts, status="ready", last_error=None):
    """
    索引发布成功后，用同一版源文件刷新 MySQL 切片快照和文档状态。

    先清空全部关系型切片，再按 RAGEngine 返回的 source -> count 重建；整个
    过程位于一个事务中，失败会整体回滚，不会留下半套数据库切片。
    """
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE rag_documents SET chunk_count=0, status=%s, last_error=%s",
                (status, last_error),
            )
            cur.execute("DELETE FROM rag_document_chunks")
            for filename, count in chunk_counts.items():
                path = document_path(filename)
                document_metadata, chunks = _metadata_snapshot(path)
                cur.execute(
                    "SELECT id FROM rag_documents WHERE filename=%s",
                    (filename,),
                )
                row = cur.fetchone()
                if row is None:
                    continue
                cur.execute(
                    "UPDATE rag_documents SET chunk_count=%s, document_metadata=%s, "
                    "status=%s, last_error=%s "
                    "WHERE filename=%s",
                    (
                        count,
                        json.dumps(document_metadata, ensure_ascii=False),
                        status,
                        last_error,
                        filename,
                    ),
                )
                _replace_document_chunks(cur, row["id"], chunks)
        conn.commit() # 事务提交点
    finally:
        conn.close()


def mark_document_error(document_id, message):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE rag_documents SET status='failed', last_error=%s WHERE id=%s",
                (str(message)[:500], document_id),
            )
        conn.commit()
    finally:
        conn.close()
