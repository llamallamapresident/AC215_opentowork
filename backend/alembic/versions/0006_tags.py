"""Topic tags: the taxonomy table, per-event tags, admin overrides, and the
view that combines them.

    tags                  contracts/taxonomy.json as rows (see app/taxonomy.py)
    event_tags            the automatic assignment: set_by 'rule' (code, from the
                          extractor's hints and the times) or 'llm' (the classifier)
    event_tag_overrides   an admin's additions and removals on top of that
    event_effective_tags  automatic minus removes plus adds, joined to the tag's
                          kind, for every query that asks what tags an event has

Keeping the admin's decisions in their own table is what lets the automatic
assignment be rewritten freely: a re-run of the rules or the classifier
replaces event_tags rows and the overrides still apply on top.

Seeds the tags table from the taxonomy file, so a fresh database has the
vocabulary as soon as `alembic upgrade head` has run.

Revision ID: 0006
Revises: 0005
Create Date: 2026-10-18
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: Union[str, None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


EFFECTIVE_TAGS_VIEW_SQL = """
CREATE VIEW event_effective_tags AS
SELECT x.event_id,
       x.tag_slug,
       t.kind,
       t.parent_slug,
       t.sort_order,
       -- The primary category as the rules or the classifier set it...
       COALESCE(bool_or(x.is_primary) FILTER (WHERE x.set_by <> 'admin'), false) AS auto_primary,
       -- ...and as an admin set it, which wins when both exist.
       COALESCE(bool_or(x.is_primary) FILTER (WHERE x.set_by = 'admin'), false)  AS admin_primary,
       min(x.set_by) AS set_by
FROM (
    SELECT et.event_id, et.tag_slug, et.is_primary, et.set_by
    FROM event_tags et
    WHERE NOT EXISTS (
        SELECT 1 FROM event_tag_overrides o
        WHERE o.event_id = et.event_id AND o.tag_slug = et.tag_slug AND o.action = 'remove'
    )
    UNION ALL
    SELECT o.event_id, o.tag_slug, o.is_primary, 'admin'
    FROM event_tag_overrides o
    WHERE o.action = 'add'
) x
JOIN tags t ON t.slug = x.tag_slug AND t.active
GROUP BY x.event_id, x.tag_slug, t.kind, t.parent_slug, t.sort_order
"""


def upgrade() -> None:
    op.create_table(
        "tags",
        sa.Column("slug", sa.Text(), primary_key=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("parent_slug", sa.Text(), sa.ForeignKey("tags.slug"), nullable=True),
        # "group" is a reserved word in SQL, hence tag_group.
        sa.Column("tag_group", sa.Text(), nullable=True),
        sa.Column("assigned_by", sa.Text(), nullable=True),
        sa.Column("fallback", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.CheckConstraint("kind IN ('category', 'subcategory', 'general')", name="tags_kind_check"),
    )
    op.create_table(
        "event_tags",
        sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tag_slug", sa.Text(), sa.ForeignKey("tags.slug"), nullable=False),
        sa.Column("set_by", sa.Text(), nullable=False),
        sa.Column("is_primary", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("event_id", "tag_slug"),
        sa.CheckConstraint("set_by IN ('rule', 'llm')", name="event_tags_set_by_check"),
    )
    op.create_index("event_tags_tag_slug_idx", "event_tags", ["tag_slug"])
    op.create_table(
        "event_tag_overrides",
        sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tag_slug", sa.Text(), sa.ForeignKey("tags.slug"), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("is_primary", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("admin_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("event_id", "tag_slug"),
        sa.CheckConstraint("action IN ('add', 'remove')", name="event_tag_overrides_action_check"),
    )
    op.execute(EFFECTIVE_TAGS_VIEW_SQL)

    # Seed from the contract file, through the psycopg connection behind
    # Alembic's engine so app.taxonomy can use its usual %s placeholders.
    # Same transaction as the DDL above.
    from app import taxonomy  # noqa: PLC0415  (alembic.ini puts backend/ on sys.path)

    taxonomy.sync(op.get_bind().connection.driver_connection)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS event_effective_tags")
    op.drop_table("event_tag_overrides")
    op.drop_index("event_tags_tag_slug_idx", table_name="event_tags")
    op.drop_table("event_tags")
    op.drop_table("tags")
