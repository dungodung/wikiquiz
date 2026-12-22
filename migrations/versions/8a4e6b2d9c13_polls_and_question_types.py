"""polls and question types

Revision ID: 8a4e6b2d9c13
Revises: 5f1d3c9a7b21
Create Date: 2026-12-21 12:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = '8a4e6b2d9c13'
down_revision = '5f1d3c9a7b21'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('quizzes', schema=None) as batch_op:
        batch_op.add_column(sa.Column('kind', sa.String(length=8), server_default='quiz', nullable=False))
    with op.batch_alter_table('questions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('settings', sa.JSON(), nullable=True))
    with op.batch_alter_table('games', schema=None) as batch_op:
        batch_op.add_column(sa.Column('hidden', sa.JSON(), nullable=True))
    with op.batch_alter_table('responses', schema=None) as batch_op:
        batch_op.add_column(sa.Column('value', sa.JSON(), nullable=True))


def downgrade():
    with op.batch_alter_table('responses', schema=None) as batch_op:
        batch_op.drop_column('value')
    with op.batch_alter_table('games', schema=None) as batch_op:
        batch_op.drop_column('hidden')
    with op.batch_alter_table('questions', schema=None) as batch_op:
        batch_op.drop_column('settings')
    with op.batch_alter_table('quizzes', schema=None) as batch_op:
        batch_op.drop_column('kind')
