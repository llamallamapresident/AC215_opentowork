"""The engagement model's registry: every nightly refit, deployed or not, and why.

Milestone 5: the nightly pass (`python -m app.ranking --offline`) used to write a
refit's weights straight into `signal_weights` whenever it had 300 pairs, judged by
nothing but its own in-sample AUC. It now holds a fifth of the pairs out, compares the
fit with the weights serving now and with the priors on them, and deploys it only when
every check passes (recommender/engagement.py `validate`). This table is the record:

    engagement_models   one row per fit the pass trained. `status` is 'deployed' (its
                        weights went into signal_weights) or 'rejected' (they did not;
                        `reason` names the first check that failed). `metrics` holds the
                        held-out AUC and log loss of the candidate, the serving weights
                        and the priors, and every check with its value and bar; `weights`
                        the candidate's coefficients, so a deployed model can be redeployed
                        by id (`--rollback`). `data_fingerprint` summarises the pairs it saw:
                        the next night retrains only when it changed (new data), unless
                        forced. `signal_weights` stays what the feed reads.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-08
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0025"
down_revision: Union[str, None] = "0024"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "engagement_models",
        sa.Column("id", sa.Integer(), sa.Identity(), primary_key=True),
        sa.Column("trained_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("n_train", sa.Integer(), nullable=False),
        sa.Column("n_holdout", sa.Integer(), nullable=False),
        sa.Column("data_fingerprint", sa.Text(), nullable=False),
        sa.Column("weights", JSONB(), nullable=False),
        sa.Column("metrics", JSONB(), nullable=False),
        sa.Column("git_commit", sa.Text(), nullable=True),
        sa.CheckConstraint("status IN ('deployed', 'rejected')", name="engagement_models_status_check"),
    )
    op.create_index("engagement_models_trained_idx", "engagement_models", ["trained_at"])


def downgrade() -> None:
    op.drop_index("engagement_models_trained_idx", table_name="engagement_models")
    op.drop_table("engagement_models")
