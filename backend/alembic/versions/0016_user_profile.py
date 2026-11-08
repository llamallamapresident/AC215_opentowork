"""The onboarding questionnaire's answers, on the account (contracts/profile.schema.json).

    users.profile       the profile as PUT /me/profile last stored it; {} until then
    users.profile_at    when it was last saved: the date its picks enter the ranking
                        totals with (app/ranking.py value_history), decaying from
                        that day like any other evidence
    users.onboarded_at  the first successful PUT, even of {} (a skipped questionnaire).
                        GET /me reports `onboarded` from it; the frontend shows the
                        questionnaire while it is null and never again after.

Revision ID: 0016
Revises: 0015
Create Date: 2026-11-07
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0016"
down_revision: Union[str, None] = "0015"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("profile", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False))
    op.add_column("users", sa.Column("profile_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("onboarded_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "onboarded_at")
    op.drop_column("users", "profile_at")
    op.drop_column("users", "profile")
