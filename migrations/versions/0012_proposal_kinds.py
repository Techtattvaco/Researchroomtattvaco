"""AI-native Phase 3: agent proposals for evidence, claims and contradictions.

Revision ID: 0012
Revises: 0010
Create Date: 2026-12-02

Widens the allowed values of ``agent_proposals.kind``. No data changes.

Merge note: Phase 2 adds revision 0011 (copilot). When both are on main, this
revision's ``down_revision`` must be "0011".
"""

from alembic import op

revision = "0012"
down_revision = "0010"
branch_labels = None
depends_on = None

NAME = "ck_agent_proposals_kind_valid"
NEW = "kind IN ('source', 'evidence', 'claim', 'contradiction')"
OLD = "kind IN ('source')"


def _replace(condition: str) -> None:
    with op.batch_alter_table("agent_proposals", schema=None) as batch_op:
        batch_op.drop_constraint(op.f(NAME), type_="check")
        batch_op.create_check_constraint("kind_valid", condition)


def upgrade() -> None:
    _replace(NEW)


def downgrade() -> None:
    op.execute("DELETE FROM agent_proposals WHERE kind <> 'source'")
    _replace(OLD)
