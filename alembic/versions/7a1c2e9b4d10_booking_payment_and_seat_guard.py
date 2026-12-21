"""booking seat/payment columns, CANCELLED status, one confirmed booking per seat

Revision ID: 7a1c2e9b4d10
Revises: dc0202e81350
Create Date: 2026-12-21 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "7a1c2e9b4d10"
down_revision: str | None = "dc0202e81350"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The ORM enum declares CANCELLED but the initial migration only created
    # PENDING/CONFIRMED/FAILED, so writing CANCELLED would fail in Postgres.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE bookingstatus ADD VALUE IF NOT EXISTS 'CANCELLED'")

    op.add_column("bookings", sa.Column("seat_label", sa.String(length=64), nullable=True))
    op.add_column("bookings", sa.Column("zone", sa.String(length=64), nullable=True))
    op.add_column("bookings", sa.Column("payment_provider", sa.String(length=32), nullable=True))
    op.add_column("bookings", sa.Column("payment_reference", sa.String(length=64), nullable=True))
    op.create_index(
        "uq_bookings_confirmed_seat",
        "bookings",
        ["match_id", "seat_sk"],
        unique=True,
        postgresql_where=sa.text("status = 'CONFIRMED'"),
    )


def downgrade() -> None:
    op.drop_index("uq_bookings_confirmed_seat", table_name="bookings")
    op.drop_column("bookings", "payment_reference")
    op.drop_column("bookings", "payment_provider")
    op.drop_column("bookings", "zone")
    op.drop_column("bookings", "seat_label")
    # Postgres cannot drop a single enum value; CANCELLED is left in place.
