"""Add source metadata for multi-format RAG imports.

Revision ID: 20261201_0005
Revises: 20261124_0004
"""
from alembic import op
import sqlalchemy as sa


revision = "20261201_0005"
down_revision = "20261124_0004"
branch_labels = None
depends_on = None


def _columns():
    return {item["name"] for item in sa.inspect(op.get_bind()).get_columns("rag_documents")}


def upgrade():
    columns = _columns()
    additions = [
        ("source_type", sa.Column("source_type", sa.String(16), nullable=False, server_default="markdown")),
        ("source_filename", sa.Column("source_filename", sa.String(255))),
        ("source_sha256", sa.Column("source_sha256", sa.String(64))),
        ("source_file_size", sa.Column("source_file_size", sa.BigInteger(), server_default="0")),
        ("parser_name", sa.Column("parser_name", sa.String(64))),
        ("parser_version", sa.Column("parser_version", sa.String(32))),
        ("conversion_warnings", sa.Column("conversion_warnings", sa.JSON())),
        ("original_storage", sa.Column("original_storage", sa.String(16), server_default="none")),
        ("original_object_key", sa.Column("original_object_key", sa.String(512))),
    ]
    for name, column in additions:
        if name not in columns:
            op.add_column("rag_documents", column)


def downgrade():
    columns = _columns()
    for name in (
        "original_object_key",
        "original_storage",
        "conversion_warnings",
        "parser_version",
        "parser_name",
        "source_file_size",
        "source_sha256",
        "source_filename",
        "source_type",
    ):
        if name in columns:
            op.drop_column("rag_documents", name)
