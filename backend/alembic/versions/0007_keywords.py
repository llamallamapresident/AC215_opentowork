"""The open keyword vocabulary the classifier grows, and its links to events.

    keywords          one row per keyword slug. usage_count is how many events
                      link to it; merged_into points at the keyword that
                      replaced it; banned keywords are dropped on sight
    keyword_aliases   spelling variants the classifier may produce, mapped to
                      the slug to use instead (filled by merges)
    event_keywords    which events carry which keyword, and who said so

Unlike the taxonomy, nothing here comes from a contract file: the model
proposes keywords, code normalizes them, and admins merge or ban the
leftovers. See docs/decisions/0002-tagging.md.

Revision ID: 0007
Revises: 0006
Create Date: 2026-10-18
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: Union[str, None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "keywords",
        sa.Column("slug", sa.Text(), primary_key=True),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("usage_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("merged_into", sa.Text(), sa.ForeignKey("keywords.slug"), nullable=True),
        sa.Column("banned", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_table(
        "keyword_aliases",
        sa.Column("alias", sa.Text(), primary_key=True),
        sa.Column("keyword_slug", sa.Text(), sa.ForeignKey("keywords.slug", ondelete="CASCADE"), nullable=False),
    )
    op.create_table(
        "event_keywords",
        sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False),
        sa.Column("keyword_slug", sa.Text(), sa.ForeignKey("keywords.slug", ondelete="CASCADE"), nullable=False),
        sa.Column("set_by", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("event_id", "keyword_slug"),
        sa.CheckConstraint("set_by IN ('llm', 'admin')", name="event_keywords_set_by_check"),
    )
    op.create_index("event_keywords_keyword_slug_idx", "event_keywords", ["keyword_slug"])


def downgrade() -> None:
    op.drop_index("event_keywords_keyword_slug_idx", table_name="event_keywords")
    op.drop_table("event_keywords")
    op.drop_table("keyword_aliases")
    op.drop_table("keywords")
