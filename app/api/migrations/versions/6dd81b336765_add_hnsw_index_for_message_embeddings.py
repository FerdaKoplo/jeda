from alembic import op
import pgvector.sqlalchemy
import sqlalchemy as sa


revision = '6dd81b336765'
down_revision = 'bd19f4d1a146'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('message_embeddings', schema=None) as batch_op:
        batch_op.create_index('ix_message_embeddings_embedding_cosine', ['embedding'], unique=False, postgresql_using='hnsw', postgresql_ops={'embedding': 'vector_cosine_ops'})


def downgrade():
    with op.batch_alter_table('message_embeddings', schema=None) as batch_op:
        batch_op.drop_index('ix_message_embeddings_embedding_cosine', postgresql_using='hnsw', postgresql_ops={'embedding': 'vector_cosine_ops'})
