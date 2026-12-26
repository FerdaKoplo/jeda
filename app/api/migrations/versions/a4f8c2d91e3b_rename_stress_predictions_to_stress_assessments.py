from alembic import op

revision = 'a4f8c2d91e3b'
down_revision = '6dd81b336765'
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column(
        'stress_predictions',
        'predicted_stress_level',
        new_column_name='stress_index',
    )
    op.rename_table('stress_predictions', 'stress_assessments')


def downgrade():
    op.rename_table('stress_assessments', 'stress_predictions')
    op.alter_column(
        'stress_predictions',
        'stress_index',
        new_column_name='predicted_stress_level',
    )
