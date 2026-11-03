"""Implicit engagement signals: the raw log, the per-pair aggregates, the learned
weights, and the population tastes.

    event_signals     one row per implicit signal the frontend reports (impression,
                      dwell, detail, link, pass), with the dwell milliseconds and the
                      list position the card was shown at. Append-only: this is the
                      training data for the engagement model and the audit trail for
                      every rebuild. Never read at feed time.
    pair_signals      one row per (user, event) pair: lifetime aggregates of the
                      signals (what the engagement model reads) plus the implicit
                      contribution currently applied to the user's totals
                      (applied_value/confidence/at, NULL while an explicit outcome
                      owns the pair). The applied_* columns are what lets a new
                      estimate replace the old one exactly.
    signal_weights    the engagement model's coefficients. Empty means the hand-set
                      priors in recommender/engagement.py; the nightly offline pass
                      (python -m app.ranking --offline) writes learned rows once
                      enough (signals, explicit outcome) pairs exist.
    population_tastes the crowd's taste per tag, recomputed by the offline pass.
                      The prior a user's own evidence shrinks toward: a brand-new
                      user is ranked by these instead of chronologically.

See docs/decisions/0006-engagement-signals.md and recommender/engagement.py.

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-02
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: Union[str, None] = "0011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "event_signals",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("ms", sa.Integer(), nullable=True),
        sa.Column("surface", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("kind IN ('impression', 'dwell', 'detail', 'link', 'pass')", name="event_signals_kind"),
    )
    op.create_index("event_signals_pair", "event_signals", ["user_id", "event_id"])
    op.create_index("event_signals_created", "event_signals", ["created_at"])

    op.create_table(
        "pair_signals",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False),
        sa.Column("impressions", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("dwell_ms", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("details", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("links", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("passes", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("rank_sum", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("rank_n", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("first_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("applied_value", sa.Double(), nullable=True),
        sa.Column("applied_confidence", sa.Double(), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("user_id", "event_id"),
    )

    op.create_table(
        "signal_weights",
        sa.Column("feature", sa.Text(), primary_key=True),
        sa.Column("weight", sa.Double(), nullable=False),
        sa.Column("source", sa.Text(), server_default=sa.text("'prior'"), nullable=False),
        sa.Column("n_pairs", sa.Integer(), nullable=True),
        sa.Column("auc", sa.Double(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )

    op.create_table(
        "population_tastes",
        sa.Column("tag_slug", sa.Text(), primary_key=True),
        sa.Column("taste", sa.Double(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("population_tastes")
    op.drop_table("signal_weights")
    op.drop_table("pair_signals")
    op.drop_index("event_signals_created", table_name="event_signals")
    op.drop_index("event_signals_pair", table_name="event_signals")
    op.drop_table("event_signals")
