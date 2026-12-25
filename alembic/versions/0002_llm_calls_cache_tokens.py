"""llm_calls: add cache_hit_tokens (DeepSeek prompt cache), for the cost estimate. [R36]

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE llm_calls ADD COLUMN cache_hit_tokens INT")


def downgrade() -> None:
    op.execute("ALTER TABLE llm_calls DROP COLUMN cache_hit_tokens")
