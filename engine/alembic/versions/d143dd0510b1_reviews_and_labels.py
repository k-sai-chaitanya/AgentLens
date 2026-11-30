"""reviews and labels

A review is now a stored decision, not a browser session. The queue is filled when a report is
recorded: every rejected finding becomes one open review with the reason its citation failed.

`labels.value` could only hold a string, which could not express the 0-4 scale calibration is
measured on, so it becomes `rating` (integer, constrained to 0-4) plus `provenance`
(`human | synthetic | model`), the ADR 0005 rule made visible in the data. One label per review:
a second decision is refused by the application, and by the unique constraint if it ever is not.

Revision ID: d143dd0510b1
Revises: 5524180b029f
Create Date: 2026-11-30 18:00:16.599968
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d143dd0510b1"
down_revision: str | None = "5524180b029f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("labels", sa.Column("rating", sa.Integer(), nullable=False, server_default="0"))
    op.add_column(
        "labels",
        sa.Column("provenance", sa.String(length=16), nullable=False, server_default="human"),
    )
    op.create_check_constraint(op.f("ck_labels_rating_range"), "labels", "rating BETWEEN 0 AND 4")
    op.create_check_constraint(
        op.f("ck_labels_provenance"), "labels", "provenance in ('human', 'synthetic', 'model')"
    )
    op.create_unique_constraint(op.f("uq_labels_review_id"), "labels", ["review_id"])
    op.drop_column("labels", "value")
    op.alter_column("labels", "rating", server_default=None)
    op.alter_column("labels", "provenance", server_default=None)


def downgrade() -> None:
    op.add_column(
        "labels",
        sa.Column("value", sa.VARCHAR(length=32), nullable=False, server_default=""),
    )
    op.drop_constraint(op.f("uq_labels_review_id"), "labels", type_="unique")
    op.drop_constraint(op.f("ck_labels_provenance"), "labels", type_="check")
    op.drop_constraint(op.f("ck_labels_rating_range"), "labels", type_="check")
    op.drop_column("labels", "provenance")
    op.drop_column("labels", "rating")
