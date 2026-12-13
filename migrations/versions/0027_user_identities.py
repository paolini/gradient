"""Identità di accesso degli utenti.

Provider e subject passano da users a user_identities, così un utente può accedere con più
identità (collegamento automatico per email verificata). Ogni utente esistente riceve la propria
identità, con l'email considerata verificata (Google la richiedeva già, UniPi è
l'account istituzionale); le sessioni ricordano il provider con cui sono state aperte. Il downgrade si rifiuta se
un utente ha più identità, perché lo schema precedente non sa rappresentarle."""
from alembic import op
import sqlalchemy as sa

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_identities",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", name="fk_user_identities_user_id_users", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("subject", sa.String(255, collation="utf8mb4_bin"), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("email_verified", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_login", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_user_identities"),
        sa.UniqueConstraint("provider", "subject", name="uq_user_identities_provider_subject"),
    )
    op.create_index("ix_user_identities_user_id", "user_identities", ["user_id"])
    bind = op.get_bind()
    bind.execute(sa.text(
        "INSERT INTO user_identities (id, user_id, provider, subject, email, email_verified, created_at, last_login)"
        " SELECT UUID(), id, provider, subject, email, TRUE, created_at, last_login FROM users"
    ))
    op.add_column("login_sessions", sa.Column("provider", sa.String(16), nullable=True))
    bind.execute(sa.text("UPDATE login_sessions s JOIN users u ON u.id = s.user_id SET s.provider = u.provider"))
    op.alter_column("login_sessions", "provider", existing_type=sa.String(16), nullable=False)
    op.drop_constraint("uq_users_provider_subject", "users", type_="unique")
    op.drop_column("users", "subject")
    op.drop_column("users", "provider")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT COUNT(*) FROM user_identities GROUP BY user_id HAVING COUNT(*) > 1 LIMIT 1")).first():
        raise RuntimeError("Downgrade impossibile: esistono utenti con più identità di accesso.")
    op.add_column("users", sa.Column("provider", sa.String(16), nullable=True))
    op.add_column("users", sa.Column("subject", sa.String(255, collation="utf8mb4_bin"), nullable=True))
    bind.execute(sa.text(
        "UPDATE users u JOIN user_identities i ON i.user_id = u.id SET u.provider = i.provider, u.subject = i.subject"
    ))
    op.alter_column("users", "provider", existing_type=sa.String(16), nullable=False)
    op.alter_column("users", "subject", existing_type=sa.String(255, collation="utf8mb4_bin"), nullable=False)
    op.create_unique_constraint("uq_users_provider_subject", "users", ["provider", "subject"])
    op.drop_column("login_sessions", "provider")
    op.drop_table("user_identities")
