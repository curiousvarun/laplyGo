"""Initial LaplyGo schema.

Revision ID: 20261206_0001
Revises:
Create Date: 2026-12-06
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261206_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=80), nullable=False),
        sa.Column(
            "timezone", sa.String(length=64), server_default="UTC", nullable=False
        ),
        sa.Column(
            "is_pro", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
        sa.Column(
            "plan_type", sa.String(length=16), server_default="free", nullable=False
        ),
        sa.Column("pro_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "lap_sparks", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "preferences",
            sa.JSON(),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "plan_type IN ('free', 'monthly', 'lifetime')",
            name="ck_users_plan_type_valid",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "focus_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("session_uuid", sa.String(length=128), nullable=False),
        sa.Column("run_id", sa.String(length=128), nullable=True),
        sa.Column(
            "session_type",
            sa.String(length=16),
            server_default="focus",
            nullable=False,
        ),
        sa.Column(
            "mode", sa.String(length=32), server_default="stopwatch", nullable=False
        ),
        sa.Column(
            "activity_name", sa.String(length=80), server_default="Focus", nullable=False
        ),
        sa.Column("activity_id", sa.String(length=80), nullable=True),
        sa.Column("activity_emoji", sa.String(length=16), nullable=True),
        sa.Column("activity_color", sa.String(length=16), nullable=True),
        sa.Column("intention_note", sa.Text(), nullable=True),
        sa.Column("summary_note", sa.Text(), nullable=True),
        sa.Column(
            "focused_seconds",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "break_seconds", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "laps", sa.JSON(), server_default=sa.text("'[]'"), nullable=False
        ),
        sa.Column("session_date", sa.Date(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "sparks_awarded",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "session_type IN ('focus', 'break')",
            name="ck_focus_sessions_session_type_valid",
        ),
        sa.CheckConstraint(
            "focused_seconds >= 0",
            name="ck_focus_sessions_focused_seconds_non_negative",
        ),
        sa.CheckConstraint(
            "break_seconds >= 0",
            name="ck_focus_sessions_break_seconds_non_negative",
        ),
        sa.CheckConstraint(
            "sparks_awarded >= 0",
            name="ck_focus_sessions_sparks_non_negative",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_focus_sessions_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_focus_sessions"),
        sa.UniqueConstraint(
            "user_id",
            "session_uuid",
            name="uq_focus_sessions_user_session_uuid",
        ),
    )
    op.create_index(
        "ix_focus_sessions_user_id", "focus_sessions", ["user_id"], unique=False
    )
    op.create_index(
        "ix_focus_sessions_user_date",
        "focus_sessions",
        ["user_id", "session_date"],
        unique=False,
    )

    op.create_table(
        "daily_builds",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("build_date", sa.Date(), nullable=False),
        sa.Column(
            "focused_seconds",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "break_seconds", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "focus_session_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "break_session_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "sparks_earned", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "stage_id",
            sa.String(length=40),
            server_default="quiet-foundation",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_daily_builds_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_daily_builds"),
        sa.UniqueConstraint("user_id", "build_date", name="uq_daily_builds_user_date"),
    )
    op.create_index(
        "ix_daily_builds_user_id", "daily_builds", ["user_id"], unique=False
    )
    op.create_index(
        "ix_daily_builds_build_date", "daily_builds", ["build_date"], unique=False
    )

    op.create_table(
        "webhook_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.String(length=255), nullable=False),
        sa.Column(
            "provider", sa.String(length=50), server_default="generic", nullable=False
        ),
        sa.Column(
            "event_type", sa.String(length=120), server_default="unknown", nullable=False
        ),
        sa.Column(
            "payload", sa.JSON(), server_default=sa.text("'{}'"), nullable=False
        ),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_webhook_events"),
    )
    op.create_index(
        "ix_webhook_events_event_id",
        "webhook_events",
        ["event_id"],
        unique=True,
    )

    op.create_table(
        "payments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "provider", sa.String(length=50), server_default="generic", nullable=False
        ),
        sa.Column("provider_payment_id", sa.String(length=255), nullable=True),
        sa.Column("event_id", sa.String(length=255), nullable=True),
        sa.Column(
            "plan_type", sa.String(length=16), server_default="monthly", nullable=False
        ),
        sa.Column(
            "status", sa.String(length=32), server_default="pending", nullable=False
        ),
        sa.Column("amount_cents", sa.Integer(), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=True),
        sa.Column(
            "raw_payload", sa.JSON(), server_default=sa.text("'{}'"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_payments_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_payments"),
        sa.UniqueConstraint(
            "provider",
            "provider_payment_id",
            name="uq_payments_provider_payment",
        ),
    )
    op.create_index("ix_payments_user_id", "payments", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_payments_user_id", table_name="payments")
    op.drop_table("payments")

    op.drop_index("ix_webhook_events_event_id", table_name="webhook_events")
    op.drop_table("webhook_events")

    op.drop_index("ix_daily_builds_build_date", table_name="daily_builds")
    op.drop_index("ix_daily_builds_user_id", table_name="daily_builds")
    op.drop_table("daily_builds")

    op.drop_index("ix_focus_sessions_user_date", table_name="focus_sessions")
    op.drop_index("ix_focus_sessions_user_id", table_name="focus_sessions")
    op.drop_table("focus_sessions")

    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")
