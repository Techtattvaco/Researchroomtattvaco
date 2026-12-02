"""AI-native Phase 5: Writer agent proposals for dossier sections.

Revision ID: 0014
Revises: 0012
Create Date: 2026-12-02

Widens the allowed values of ``agent_proposals.kind`` with 'dossier_section'. Additive: older
code never writes it, so the database can be upgraded before the code is deployed.

Merge note: Phase 4 adds revision 0013. When both are on main, ``down_revision`` must be "0013".
"""

from alembic import op

revision = "0014"
down_revision = "0012"
branch_labels = None
depends_on = None

NAME = "ck_agent_proposals_kind_valid"
NEW = "kind IN ('source', 'evidence', 'claim', 'contradiction', 'dossier_section')"
OLD = "kind IN ('source', 'evidence', 'claim', 'contradiction')"


def _replace(condition: str) -> None:
    with op.batch_alter_table("agent_proposals", schema=None) as batch_op:
        batch_op.drop_constraint(op.f(NAME), type_="check")
        batch_op.create_check_constraint("kind_valid", condition)


def upgrade() -> None:
    _replace(NEW)


def downgrade() -> None:
    op.execute("DELETE FROM agent_proposals WHERE kind = 'dossier_section'")
    _replace(OLD)
