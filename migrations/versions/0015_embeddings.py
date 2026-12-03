"""embeddings for search by meaning, and evaluation runs

AI-native Phase 6: the ``eval_runs`` table (live quality-suite results, shown on the Admin page),
and the ``embeddings`` table (one vector per evidence record, claim, document
passage or source). On PostgreSQL it uses pgvector (installed in the ``extensions`` schema, as
Supabase recommends) with an HNSW index for cosine similarity, and row-level security like every
other table. On SQLite the vector is a JSON list. Additive only, and the rows are derived data:
the downgrade simply drops them.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-03

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0015'
down_revision: Union[str, Sequence[str], None] = '0014'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DIMENSIONS = 384


def upgrade() -> None:
    postgres = op.get_context().dialect.name == "postgresql"
    if postgres:
        op.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions")
        vector = sa.types.UserDefinedType()
        vector.get_col_spec = lambda **kw: f"vector({DIMENSIONS})"  # resolved via search_path
        embedding_type = vector
    else:
        embedding_type = sa.JSON()
    op.create_table('embeddings',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('ref_id', sa.Integer(), nullable=False),
    sa.Column('research_session_id', sa.Integer(), nullable=True),
    sa.Column('content_hash', sa.String(length=64), nullable=False),
    sa.Column('model', sa.String(length=64), nullable=False),
    sa.Column('embedding', embedding_type, nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_embeddings')),
    sa.UniqueConstraint('kind', 'ref_id', name=op.f('uq_embeddings_kind_ref_id'))
    )
    with op.batch_alter_table('embeddings', schema=None) as batch_op:
        batch_op.create_index('ix_embeddings_session_kind', ['research_session_id', 'kind'], unique=False)
    op.create_table('eval_runs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('suite', sa.String(length=64), nullable=False),
    sa.Column('model', sa.String(length=100), nullable=False),
    sa.Column('prompts', sa.JSON(), nullable=False),
    sa.Column('cases', sa.Integer(), nullable=False),
    sa.Column('passed', sa.Integer(), nullable=False),
    sa.Column('input_tokens', sa.Integer(), nullable=False),
    sa.Column('output_tokens', sa.Integer(), nullable=False),
    sa.Column('cost_usd', sa.Double(), nullable=True),
    sa.Column('git_commit', sa.String(length=40), nullable=True),
    sa.Column('details', sa.JSON(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_eval_runs'))
    )
    with op.batch_alter_table('eval_runs', schema=None) as batch_op:
        batch_op.create_index('ix_eval_runs_suite_created', ['suite', 'created_at'], unique=False)
    if postgres:
        op.execute("CREATE INDEX ix_embeddings_vector ON embeddings USING hnsw (embedding vector_cosine_ops)")
        op.execute("ALTER TABLE embeddings ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE eval_runs ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    with op.batch_alter_table('eval_runs', schema=None) as batch_op:
        batch_op.drop_index('ix_eval_runs_suite_created')
    op.drop_table('eval_runs')
    if op.get_context().dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS ix_embeddings_vector")
    with op.batch_alter_table('embeddings', schema=None) as batch_op:
        batch_op.drop_index('ix_embeddings_session_kind')
    op.drop_table('embeddings')
    # The vector extension is left installed: other projects may use it, and it is harmless.
