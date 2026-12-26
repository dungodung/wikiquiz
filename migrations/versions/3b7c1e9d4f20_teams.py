"""teams

Revision ID: 3b7c1e9d4f20
Revises: 8a4e6b2d9c13
Create Date: 2026-12-26 12:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = '3b7c1e9d4f20'
down_revision = '8a4e6b2d9c13'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'teams',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('game_id', sa.Integer(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=32), nullable=False),
        sa.Column('color', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['game_id'], ['games.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_teams_game_id'), 'teams', ['game_id'], unique=False)
    with op.batch_alter_table('games', schema=None) as batch_op:
        batch_op.add_column(sa.Column('team_scoring', sa.String(length=8), nullable=True))
        batch_op.add_column(sa.Column('team_join', sa.String(length=8), server_default='choose', nullable=False))
    with op.batch_alter_table('players', schema=None) as batch_op:
        batch_op.add_column(sa.Column('team_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_players_team_id'), ['team_id'], unique=False)
        batch_op.create_foreign_key('fk_players_team_id_teams', 'teams', ['team_id'], ['id'], ondelete='SET NULL')


def downgrade():
    with op.batch_alter_table('players', schema=None) as batch_op:
        batch_op.drop_constraint('fk_players_team_id_teams', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_players_team_id'))
        batch_op.drop_column('team_id')
    with op.batch_alter_table('games', schema=None) as batch_op:
        batch_op.drop_column('team_join')
        batch_op.drop_column('team_scoring')
    op.drop_index(op.f('ix_teams_game_id'), table_name='teams')
    op.drop_table('teams')
