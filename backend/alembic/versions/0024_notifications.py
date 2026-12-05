"""Notifications: the daily email, WhatsApp (the chatbot and RSVP reminders), and a log of what was sent.

docs/decisions/0010-notifications.md. Five changes:

    users                    email_digest       the daily email, opt-in (false until the user turns it on)
                             email_digest_at    when it was last turned on, for the record
                             whatsapp_number    E.164 ("+16175551234"), set when the user sends LINK <code>
                                                from that phone; unique, so a phone speaks for one account
                             whatsapp_linked_at
                             whatsapp_reminders RSVP reminders over WhatsApp, on by default once linked
                             whatsapp_last_inbound_at
                                                the user's last message to the bot: within 24 hours a reply
                                                may be free-form (WhatsApp's customer service window), past
                                                it only an approved template may be sent
    notifications            one row per thing sent or tried: (user, kind, ref) is unique, so a
                             rerun of the digest or the reminder job never sends twice. `ref` is the
                             New York day for a digest, "<event id>@<start time>" for a reminder (a
                             moved event earns a new one). Status and an error class only: never the
                             message itself.
    whatsapp_link_codes      the short code /profile shows for linking a phone; one per user, ten
                             minutes.
    whatsapp_conversations   the chatbot's memory: the last six turns, the last plan and the last
                             answer's leftovers ("more"), per user. What students typed, kept for 24
                             hours after their last message and then deleted (the reminder job
                             purges); the one place Yardbird stores it, by decision 0010.
    whatsapp_inbound         message ids already handled: Meta re-delivers a webhook it thinks
                             failed, and a question must not be answered twice. Kept a week.

Revision ID: 0024
Revises: 0023
Create Date: 2026-11-28
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0024"
down_revision: Union[str, None] = "0023"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("email_digest", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("users", sa.Column("email_digest_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("whatsapp_number", sa.Text(), nullable=True))
    op.add_column("users", sa.Column("whatsapp_linked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("whatsapp_reminders", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("users", sa.Column("whatsapp_last_inbound_at", sa.DateTime(timezone=True), nullable=True))
    op.create_unique_constraint("users_whatsapp_number_key", "users", ["whatsapp_number"])
    op.create_check_constraint("users_whatsapp_number_check", "users", r"whatsapp_number ~ '^\+[1-9][0-9]{6,14}$'")

    op.create_table(
        "notifications",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("ref", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        # The provider's id for the message (Meta's wamid), to match a delivery report; an
        # error's class ("smtp", "http 400", "not_configured") when it failed. Never text.
        sa.Column("provider_id", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("user_id", "kind", "ref", name="notifications_once_key"),
        sa.CheckConstraint("kind IN ('digest', 'reminder')", name="notifications_kind_check"),
        sa.CheckConstraint("channel IN ('email', 'whatsapp')", name="notifications_channel_check"),
        sa.CheckConstraint("status IN ('sent', 'failed', 'skipped')", name="notifications_status_check"),
    )

    op.create_table(
        "whatsapp_link_codes",
        sa.Column("code", sa.Text(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
                  unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )

    op.create_table(
        "whatsapp_conversations",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("turns", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("last_plan", JSONB(), nullable=True),
        sa.Column("last_more", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("whatsapp_conversations_updated_idx", "whatsapp_conversations", ["updated_at"])

    op.create_table(
        "whatsapp_inbound",
        sa.Column("message_id", sa.Text(), primary_key=True),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("whatsapp_inbound_received_idx", "whatsapp_inbound", ["received_at"])


def downgrade() -> None:
    op.drop_index("whatsapp_inbound_received_idx", table_name="whatsapp_inbound")
    op.drop_table("whatsapp_inbound")
    op.drop_index("whatsapp_conversations_updated_idx", table_name="whatsapp_conversations")
    op.drop_table("whatsapp_conversations")
    op.drop_table("whatsapp_link_codes")
    op.drop_table("notifications")
    op.drop_constraint("users_whatsapp_number_check", "users", type_="check")
    op.drop_constraint("users_whatsapp_number_key", "users", type_="unique")
    for column in ("whatsapp_last_inbound_at", "whatsapp_reminders", "whatsapp_linked_at", "whatsapp_number",
                   "email_digest_at", "email_digest"):
        op.drop_column("users", column)
