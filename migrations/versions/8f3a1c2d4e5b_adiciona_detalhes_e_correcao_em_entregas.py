"""adiciona detalhes e correcao em entregas

Revision ID: 8f3a1c2d4e5b
Revises: 26f509f2b338
Create Date: 2026-12-06 12:47:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8f3a1c2d4e5b'
down_revision: Union[str, Sequence[str], None] = '26f509f2b338'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('entregas', sa.Column('conteudo', sa.String(), nullable=True))
    op.add_column('entregas', sa.Column('arquivo_nome', sa.String(), nullable=True))
    op.add_column('entregas', sa.Column('arquivo_caminho', sa.String(), nullable=True))
    op.add_column('entregas', sa.Column('nota', sa.Float(), nullable=True))
    op.add_column('entregas', sa.Column('feedback', sa.String(), nullable=True))
    op.add_column('entregas', sa.Column('corrigida_em', sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column('entregas', 'corrigida_em')
    op.drop_column('entregas', 'feedback')
    op.drop_column('entregas', 'nota')
    op.drop_column('entregas', 'arquivo_caminho')
    op.drop_column('entregas', 'arquivo_nome')
    op.drop_column('entregas', 'conteudo')
