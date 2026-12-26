"""self-paced games

Revision ID: 6d2f8a1c5e37
Revises: 3b7c1e9d4f20
Create Date: 2026-12-26 14:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = '6d2f8a1c5e37'
down_revision = '3b7c1e9d4f20'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('games', schema=None) as batch_op:
        batch_op.add_column(sa.Column('mode', sa.String(length=8), server_default='live', nullable=False))
        batch_op.add_column(sa.Column('closes_at', sa.DateTime(), nullable=True))
    with op.batch_alter_table('players', schema=None) as batch_op:
        batch_op.add_column(sa.Column('position', sa.Integer(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('question_started_ms', sa.BigInteger(), nullable=True))
        batch_op.add_column(sa.Column('finished_at', sa.DateTime(), nullable=True))


def downgrade():
    with op.batch_alter_table('players', schema=None) as batch_op:
        batch_op.drop_column('finished_at')
        batch_op.drop_column('question_started_ms')
        batch_op.drop_column('position')
    with op.batch_alter_table('games', schema=None) as batch_op:
        batch_op.drop_column('closes_at')
        batch_op.drop_column('mode')
