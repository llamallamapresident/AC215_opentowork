"""Retrieval for POST /ask: event text in chunks, each with a pgvector embedding.

    event_chunks     one row per chunk of an event's text (app/chunking.py):
                     the chunk itself, a hash of it, its 768-d embedding from
                     llm-service, and which model produced it. ON DELETE
                     CASCADE, so deleting an event drops its vectors.
    events.embedded_hash / embedded_at
                     what the embedder last turned into chunks, so an
                     unchanged event costs nothing on the next run. Columns
                     the extractor's upsert never names, like enriched_hash.

The index is HNSW over cosine distance. 768 dimensions is a team decision
(docs/decisions/0001-llm-serving.md): pgvector cannot index above ~2000, and
changing the embedding model means re-embedding everything, which is what
embedding_model is recorded for.

The vector type comes from the pgvector extension, which the
pgvector/pgvector:pg17 image (docker-compose.yml, k8s/10-postgres.yaml, CI)
ships. A plain Postgres image fails here with "extension not available".

Revision ID: 0009
Revises: 0008
Create Date: 2026-10-19
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

EMBEDDING_DIM = 768


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(f"""
        CREATE TABLE event_chunks (
            id              BIGSERIAL PRIMARY KEY,
            event_id        INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
            chunk_index     INTEGER NOT NULL,
            content         TEXT NOT NULL,
            content_hash    TEXT NOT NULL,
            embedding       vector({EMBEDDING_DIM}) NOT NULL,
            embedding_model TEXT NOT NULL,
            embedded_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (event_id, chunk_index)
        )
    """)
    op.execute("CREATE INDEX event_chunks_embedding_idx ON event_chunks USING hnsw (embedding vector_cosine_ops)")
    op.execute("CREATE INDEX event_chunks_event_id_idx ON event_chunks (event_id)")
    op.add_column("events", sa.Column("embedded_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("events", sa.Column("embedded_hash", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("events", "embedded_hash")
    op.drop_column("events", "embedded_at")
    op.execute("DROP TABLE IF EXISTS event_chunks")
    # The extension stays: dropping it would also drop any other vector column.
