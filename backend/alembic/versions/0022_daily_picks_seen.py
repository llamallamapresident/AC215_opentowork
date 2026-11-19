"""Daily picks: scout_picks becomes the store for the assistant's daily pop-up (app/assistant.py).

One row per user per America/New_York day, as before (0017). What changes:

    seen_at      when the pop-up was first shown that day (POST /me/picks/seen). A row
                 can exist for this alone, with no picks, so generated_at and
                 profile_hash become nullable and requested/candidates default to 0.
    mode         'ai' for a set the model chose. Model-free fallback sets are never
                 stored, so a row holds AI picks iff mode = 'ai'; NULL is a seen-only row.
    refreshes    how many times "Get 3 more" regenerated the day's set (at most 3).

Stored picks change shape from Scout's [{event_id, reason}] to the assistant's
[{event_id, why, via}]; existing rows are rewritten with via 'taste' (Scout ranked the
profile against the feed) and marked mode 'ai'. profile_hash now holds the written
profile's hash (app/persona.py), for diagnostics only, never as a cache key. Beside the
token counts, `usage` carries the prompt version a set was made with (an older one is
remade) and the events the sets a refresh replaced had picked (never picked again).

Raw SQL, idempotent in both directions, so the migration can be re-run on a database
that already has part of it.

Revision ID: 0022
Revises: 0021
Create Date: 2026-11-18
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0022"
down_revision: Union[str, None] = "0021"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE scout_picks ADD COLUMN IF NOT EXISTS seen_at TIMESTAMPTZ NULL;
        ALTER TABLE scout_picks ADD COLUMN IF NOT EXISTS mode TEXT NULL
            CONSTRAINT scout_picks_mode_check CHECK (mode IN ('ai', 'fallback'));
        ALTER TABLE scout_picks ADD COLUMN IF NOT EXISTS refreshes INT NOT NULL DEFAULT 0;
        ALTER TABLE scout_picks ALTER COLUMN generated_at DROP NOT NULL;
        ALTER TABLE scout_picks ALTER COLUMN profile_hash DROP NOT NULL;
        ALTER TABLE scout_picks ALTER COLUMN requested SET DEFAULT 0;
        ALTER TABLE scout_picks ALTER COLUMN candidates SET DEFAULT 0;
    """)
    # Scout's rows: {event_id, reason} -> {event_id, why, via}. Only rows still holding
    # the old shape are touched, so a second run changes nothing.
    op.execute("""
        UPDATE scout_picks AS s
        SET picks = (
                SELECT COALESCE(jsonb_agg(
                           jsonb_build_object('event_id', p -> 'event_id',
                                              'why', COALESCE(p -> 'why', p -> 'reason', to_jsonb(''::text)),
                                              'via', COALESCE(p -> 'via', to_jsonb('taste'::text)))
                           ORDER BY n), '[]'::jsonb)
                FROM jsonb_array_elements(s.picks) WITH ORDINALITY AS t(p, n)
            ),
            mode = COALESCE(s.mode, 'ai')
        WHERE s.generated_at IS NOT NULL
          AND (s.mode IS NULL
               OR EXISTS (SELECT 1 FROM jsonb_array_elements(s.picks) AS p WHERE p ? 'reason'));
    """)


def downgrade() -> None:
    # Seen-only rows have no picks to go back to, and 0017's NOT NULLs would refuse them.
    op.execute("""
        DELETE FROM scout_picks WHERE generated_at IS NULL;
        UPDATE scout_picks AS s
        SET picks = (
                SELECT COALESCE(jsonb_agg(
                           jsonb_build_object('event_id', p -> 'event_id',
                                              'reason', COALESCE(p -> 'reason', p -> 'why', to_jsonb(''::text)))
                           ORDER BY n), '[]'::jsonb)
                FROM jsonb_array_elements(s.picks) WITH ORDINALITY AS t(p, n)
            )
        WHERE EXISTS (SELECT 1 FROM jsonb_array_elements(s.picks) AS p WHERE NOT p ? 'reason');
        UPDATE scout_picks SET profile_hash = '' WHERE profile_hash IS NULL;
        ALTER TABLE scout_picks ALTER COLUMN generated_at SET NOT NULL;
        ALTER TABLE scout_picks ALTER COLUMN profile_hash SET NOT NULL;
        ALTER TABLE scout_picks ALTER COLUMN requested DROP DEFAULT;
        ALTER TABLE scout_picks ALTER COLUMN candidates DROP DEFAULT;
        ALTER TABLE scout_picks DROP COLUMN IF EXISTS refreshes;
        ALTER TABLE scout_picks DROP COLUMN IF EXISTS mode;
        ALTER TABLE scout_picks DROP COLUMN IF EXISTS seen_at;
    """)
