"""Condivisione delle tabelle.

Una tabella può essere condivisa con utenti che non sono docenti del corso: ogni condivisione ha
utenti, entrati con un invito monouso, e colonne in lettura o in scrittura. Tutto si elimina in
cascata con la tabella, con la colonna o con l'utente."""
from alembic import op
import sqlalchemy as sa

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "table_shares",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("table_id", sa.String(36), sa.ForeignKey("course_tables.id", name="fk_table_shares_table_id_course_tables", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_table_shares"),
    )
    op.create_index("ix_table_shares_table_id", "table_shares", ["table_id"])
    op.create_table(
        "table_share_members",
        sa.Column("share_id", sa.String(36), sa.ForeignKey("table_shares.id", name="fk_table_share_members_share_id_table_shares", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", name="fk_table_share_members_user_id_users", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("share_id", "user_id", name="pk_table_share_members"),
    )
    op.create_index("ix_table_share_members_user_id", "table_share_members", ["user_id"])
    op.create_table(
        "table_share_columns",
        sa.Column("share_id", sa.String(36), sa.ForeignKey("table_shares.id", name="fk_table_share_columns_share_id_table_shares", ondelete="CASCADE"), nullable=False),
        sa.Column("column_id", sa.String(36), sa.ForeignKey("table_columns.id", name="fk_table_share_columns_column_id_table_columns", ondelete="CASCADE"), nullable=False),
        sa.Column("write", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("share_id", "column_id", name="pk_table_share_columns"),
    )
    op.create_index("ix_table_share_columns_column_id", "table_share_columns", ["column_id"])
    op.create_table(
        "table_share_invitations",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("share_id", sa.String(36), sa.ForeignKey("table_shares.id", name="fk_table_share_invitations_share_id_table_shares", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id", name="fk_table_share_invitations_created_by_users", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_table_share_invitations"),
        sa.UniqueConstraint("token_hash", name="uq_table_share_invitations_token_hash"),
    )
    op.create_index("ix_table_share_invitations_share_id", "table_share_invitations", ["share_id"])
    op.create_index("ix_table_share_invitations_created_by", "table_share_invitations", ["created_by"])


def downgrade() -> None:
    op.drop_table("table_share_invitations")
    op.drop_table("table_share_columns")
    op.drop_table("table_share_members")
    op.drop_table("table_shares")
