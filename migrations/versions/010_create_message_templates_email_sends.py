"""Create message_templates and email_sends tables.

message_templates stores per-tenant and platform-default (tenant_id IS NULL)
email templates keyed by (template_key, language). Platform defaults are
seeded here as superuser so RLS WITH CHECK does not block them.

email_sends is an idempotency log — one row per (alert_id, template_key).
No updates ever happen; the table intentionally has no updated_at column and
no UPDATE/DELETE grants.

Revision ID: 010
Revises: 009
Create Date: 2026-05-03
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision: str = "010"
down_revision: Union[str, None] = "009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # message_templates
    # ------------------------------------------------------------------
    op.create_table(
        "message_templates",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
            primary_key=True,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("template_key", sa.Text(), nullable=False),
        sa.Column("language", sa.Text(), server_default="en", nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("body_html", sa.Text(), nullable=False),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )

    # Partial unique indexes to handle nullable tenant_id correctly.
    # A plain unique constraint on (tenant_id, template_key, language) would
    # allow duplicate NULL-tenant rows because NULL != NULL in SQL.
    op.create_index(
        "uq_msg_tmpl_tenant",
        "message_templates",
        ["tenant_id", "template_key", "language"],
        unique=True,
        postgresql_where=sa.text("tenant_id IS NOT NULL"),
    )
    op.create_index(
        "uq_msg_tmpl_platform",
        "message_templates",
        ["template_key", "language"],
        unique=True,
        postgresql_where=sa.text("tenant_id IS NULL"),
    )

    op.execute("ALTER TABLE message_templates ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE message_templates FORCE ROW LEVEL SECURITY")

    # SELECT: platform defaults (NULL tenant) are visible to all tenants;
    # tenant rows are visible only to the owning tenant.
    op.execute(
        """
        CREATE POLICY tenant_isolation_select ON message_templates
        FOR SELECT
        USING (
            tenant_id IS NULL
            OR tenant_id = current_setting('app.tenant_id', TRUE)::uuid
        )
        """
    )

    # INSERT/UPDATE: tenants may only write their own rows.
    # Platform defaults (tenant_id IS NULL) must be inserted as superuser
    # (e.g. via migration), which bypasses RLS.
    op.execute(
        """
        CREATE POLICY tenant_isolation_write ON message_templates
        FOR ALL
        WITH CHECK (
            tenant_id = current_setting('app.tenant_id', TRUE)::uuid
        )
        """
    )

    op.execute(
        """
        CREATE TRIGGER set_message_templates_updated_at
        BEFORE UPDATE ON message_templates
        FOR EACH ROW EXECUTE FUNCTION update_updated_at_column()
        """
    )

    # taa_app: SELECT only — platform defaults inserted by migrations as superuser.
    op.execute("GRANT SELECT ON message_templates TO taa_app")

    # ------------------------------------------------------------------
    # Seed 5 platform-default templates (tenant_id = NULL).
    # Inserted as superuser (migration context), so RLS WITH CHECK is bypassed.
    # Parameterised via bindparams to avoid any SQL injection risk.
    # ------------------------------------------------------------------
    seed_sql = sa.text(
        "INSERT INTO message_templates"
        " (template_key, language, subject, body_html, body_text)"
        " VALUES"
        " (:template_key, 'en', :subject, :body_html, :body_text)"
    )

    op.execute(
        seed_sql.bindparams(
            template_key="consecutive_miss_recruiter",
            subject="Action Required: {candidate_name} has multiple missing timesheets",
            body_html=(
                "<p>Hi,</p>"
                "<p><strong>{candidate_name}</strong> at <strong>{client_name}</strong>"
                " has missed multiple timesheet submissions."
                " The most recent period ended <strong>{period_end}</strong>.</p>"
                "<p>Please follow up with the employee directly.</p>"
                "<p>— Time Anomaly Agent</p>"
            ),
            body_text=(
                "Hi,\n\n"
                "{candidate_name} at {client_name} has missed multiple timesheet submissions."
                " The most recent period ended {period_end}.\n\n"
                "Please follow up with the employee directly.\n\n"
                "— Time Anomaly Agent"
            ),
        )
    )

    op.execute(
        seed_sql.bindparams(
            template_key="consecutive_miss_employee",
            subject="Action Required: Multiple missing timesheets for {candidate_name}",
            body_html=(
                "<p>Hi <strong>{candidate_name}</strong>,</p>"
                "<p>You have multiple missing timesheet submissions at"
                " <strong>{client_name}</strong>."
                " The most recent period ended <strong>{period_end}</strong>.</p>"
                "<p>Please submit your timesheets as soon as possible.</p>"
                "<p>— Time Anomaly Agent</p>"
            ),
            body_text=(
                "Hi {candidate_name},\n\n"
                "You have multiple missing timesheet submissions at {client_name}."
                " The most recent period ended {period_end}.\n\n"
                "Please submit your timesheets as soon as possible.\n\n"
                "— Time Anomaly Agent"
            ),
        )
    )

    op.execute(
        seed_sql.bindparams(
            template_key="agent_ended_placement_recruiter",
            subject="Placement Ended: {candidate_name} at {client_name}",
            body_html=(
                "<p>Hi,</p>"
                "<p>The placement for <strong>{candidate_name}</strong> at"
                " <strong>{client_name}</strong> has been automatically ended by the"
                " Time Anomaly Agent due to no timesheet activity."
                " The last period was week ending <strong>{period_end}</strong>.</p>"
                "<p>Please review and take any necessary follow-up action.</p>"
                "<p>— Time Anomaly Agent</p>"
            ),
            body_text=(
                "Hi,\n\n"
                "The placement for {candidate_name} at {client_name} has been automatically"
                " ended by the Time Anomaly Agent due to no timesheet activity."
                " The last period was week ending {period_end}.\n\n"
                "Please review and take any necessary follow-up action.\n\n"
                "— Time Anomaly Agent"
            ),
        )
    )

    op.execute(
        seed_sql.bindparams(
            template_key="contact_candidate_to_end_placement",
            subject="Your assignment at {client_name} — action required",
            body_html=(
                "<p>Hi <strong>{candidate_name}</strong>,</p>"
                "<p>We have not received your timesheet for the period ending"
                " <strong>{period_end}</strong> at <strong>{client_name}</strong>."
                " If your assignment has ended, please let us know your last day so we"
                " can update our records.</p>"
                "<p>— Time Anomaly Agent</p>"
            ),
            body_text=(
                "Hi {candidate_name},\n\n"
                "We have not received your timesheet for the period ending {period_end}"
                " at {client_name}."
                " If your assignment has ended, please let us know your last day so we"
                " can update our records.\n\n"
                "— Time Anomaly Agent"
            ),
        )
    )

    op.execute(
        seed_sql.bindparams(
            template_key="biz_outreach_request_recruiter",
            subject="Escalation: {candidate_name} timesheet issue requires your attention",
            body_html=(
                "<p>Hi,</p>"
                "<p>Automated outreach to <strong>{candidate_name}</strong> at"
                " <strong>{client_name}</strong> has been exhausted without resolution"
                " for the period ending <strong>{period_end}</strong>.</p>"
                "<p>This alert has been escalated to the HITL dashboard for your review."
                " Please log in to take action.</p>"
                "<p>— Time Anomaly Agent</p>"
            ),
            body_text=(
                "Hi,\n\n"
                "Automated outreach to {candidate_name} at {client_name} has been exhausted"
                " without resolution for the period ending {period_end}.\n\n"
                "This alert has been escalated to the HITL dashboard for your review."
                " Please log in to take action.\n\n"
                "— Time Anomaly Agent"
            ),
        )
    )

    # ------------------------------------------------------------------
    # email_sends
    # ------------------------------------------------------------------
    op.create_table(
        "email_sends",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
            primary_key=True,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "alert_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_alerts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("template_key", sa.Text(), nullable=False),
        sa.Column("resend_message_id", sa.Text(), nullable=True),
        sa.Column("to_email", sa.Text(), nullable=False),
        sa.Column(
            "sent_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )

    op.create_unique_constraint(
        "uq_email_sends_alert_template", "email_sends", ["alert_id", "template_key"]
    )
    op.create_index(
        "idx_email_sends_tenant_alert", "email_sends", ["tenant_id", "alert_id"]
    )

    op.execute("ALTER TABLE email_sends ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE email_sends FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation_policy ON email_sends
        USING (tenant_id = current_setting('app.tenant_id', TRUE)::uuid)
        """
    )

    # No UPDATE/DELETE — idempotency log only.
    op.execute("GRANT SELECT, INSERT ON email_sends TO taa_app")


def downgrade() -> None:
    # Reverse order: email_sends first, then message_templates.

    # email_sends
    op.execute("REVOKE SELECT, INSERT ON email_sends FROM taa_app")
    op.execute("DROP POLICY IF EXISTS tenant_isolation_policy ON email_sends")
    op.drop_index("idx_email_sends_tenant_alert", table_name="email_sends")
    op.drop_constraint("uq_email_sends_alert_template", "email_sends", type_="unique")
    op.drop_table("email_sends")

    # message_templates
    op.execute("REVOKE SELECT ON message_templates FROM taa_app")
    op.execute(
        "DROP TRIGGER IF EXISTS set_message_templates_updated_at ON message_templates"
    )
    op.execute("DROP POLICY IF EXISTS tenant_isolation_write ON message_templates")
    op.execute("DROP POLICY IF EXISTS tenant_isolation_select ON message_templates")
    op.drop_index("uq_msg_tmpl_platform", table_name="message_templates")
    op.drop_index("uq_msg_tmpl_tenant", table_name="message_templates")
    op.drop_table("message_templates")
