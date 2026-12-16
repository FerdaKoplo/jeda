"""rename stress_predictions to stress_assessments

Revision ID: a4f8c2d91e3b
Revises: 6dd81b336765
Create Date: 2026-12-16 15:40:00.000000

"""
from alembic import op

# revision identifiers, used by Alembic.
revision = 'a4f8c2d91e3b'
down_revision = '6dd81b336765'
branch_labels = None
depends_on = None


def upgrade():
    """Rename stress_predictions table and predicted_stress_level column."""
    op.alter_column(
        'stress_predictions',
        'predicted_stress_level',
        new_column_name='stress_index',
    )
    op.rename_table('stress_predictions', 'stress_assessments')


def downgrade():
    """Restore original stress_predictions table and column names."""
    op.rename_table('stress_assessments', 'stress_predictions')
    op.alter_column(
        'stress_predictions',
        'stress_index',
        new_column_name='predicted_stress_level',
    )
