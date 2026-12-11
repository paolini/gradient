"""Link pubblico con le risposte giuste del compito, attivato dal docente.

Il codice del link è in chiaro: il docente deve poterlo rivedere e dettare agli studenti."""
from alembic import op
import sqlalchemy as sa

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("exams", sa.Column("answers_token", sa.String(16), nullable=True))
    op.create_unique_constraint("uq_exams_answers_token", "exams", ["answers_token"])


def downgrade():
    op.drop_constraint("uq_exams_answers_token", "exams", type_="unique")
    op.drop_column("exams", "answers_token")
