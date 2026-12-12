"""Link delle risposte attivabile e disattivabile senza cambiare il codice.

Il codice si crea una volta (per stampare il QR prima della prova) e resta lo stesso;
answers_enabled dice se il link mostra le risposte. I link esistenti restano attivi."""
from alembic import op
import sqlalchemy as sa

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("exams", sa.Column("answers_enabled", sa.Boolean(), nullable=False, server_default="0"))
    op.execute("UPDATE exams SET answers_enabled = 1 WHERE answers_token IS NOT NULL")


def downgrade():
    op.execute("UPDATE exams SET answers_token = NULL WHERE answers_enabled = 0")
    op.drop_column("exams", "answers_enabled")
