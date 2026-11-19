"""Profile v2: stored profiles lose the five free-text fields.

Profile schema v2 (contracts/profile.schema.json) is picks only: categories,
subcategories, tags and sources, each with a less_ twin. The free text (about,
interests, looking_for, avoid, availability) was read by Scout's prompt and
nothing else; the assistant now reads the written profile the backend builds
from the picks (app/persona.py), never words a user typed about themselves. So
the text is taken out of every stored profile. The picks, profile_at and
onboarded_at stay as they are: an account that finished the questionnaire is
still onboarded, and no ranking rebuild is needed, because the text never
entered the totals.

Raw SQL, idempotent: only profiles that still hold one of the keys are touched,
so running it again changes nothing.

The downgrade is deliberately a no-op. The text is gone and there is nothing to
put back, and a profile without text fields was already valid under v1 (every
field was optional), so the old code reads what this leaves.

Revision ID: 0021
Revises: 0020
Create Date: 2026-11-18
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0021"
down_revision: Union[str, None] = "0020"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        UPDATE users
        SET profile = profile - 'about' - 'interests' - 'looking_for' - 'avoid' - 'availability'
        WHERE profile ?| array['about', 'interests', 'looking_for', 'avoid', 'availability']
    """)


def downgrade() -> None:
    # Nothing to restore: see the module docstring.
    pass
