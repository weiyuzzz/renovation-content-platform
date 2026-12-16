from sqlalchemy import (
    JSON, BigInteger, Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey,
    Index, Integer, Numeric, String, Table, Text, UniqueConstraint, false, func, true,
)

from sqlalchemy.dialects import mysql

from app.core.database import Base

metadata = Base.metadata


def field(name, length, *, nullable=False):
    return Column(name, String(length), nullable=nullable)


def parent(name, table, *, nullable=False, primary=False):
    return Column(name, String(36), ForeignKey(f"{table}.id"), nullable=nullable, primary_key=primary)


def scoped_table(name, *columns, composite=False):
    identity = [] if composite else [Column("id", String(36), primary_key=True)]
    return Table(
        name, metadata, *identity, *columns,
        Column("seed_namespace", String(32), index=True),
        Column("created_at", DateTime, nullable=False, server_default=func.now()),
    )


seed_dataset = Table("seed_dataset", metadata, Column("name", String(32), primary_key=True))
role = scoped_table("role", field("code", 40), field("name", 80), UniqueConstraint("code"))
user = scoped_table(
    "user_account", field("username", 80), field("display_name", 100),
    field("password_hash", 255, nullable=True), Column("enabled", Boolean, nullable=False),
    Column("failed_attempts", Integer, nullable=False, server_default="0"), Column("blocked_until", DateTime),
    UniqueConstraint("username"),
)

workspace_session = scoped_table(
    "mock_workspace_session", parent("user_id", "user_account"),
    field("token_hash", 64), field("csrf_token", 64),
    Column("expires_at", DateTime, nullable=False, index=True), UniqueConstraint("token_hash"),
)
user_session = scoped_table(
    "user_session", parent("user_id", "user_account"),
    field("token_hash", 64), field("csrf_token", 64),
    Column("expires_at", DateTime, nullable=False, index=True), UniqueConstraint("token_hash"),
)
ip = scoped_table(
    "ip_account", field("canonical_name", 100), Column("positioning", Text, nullable=False),
    Column("voice", Text, nullable=False), Column("audience", Text, nullable=False),
    Column("avoid_topics", JSON, nullable=False), Column("must_topics", JSON, nullable=False),
    parent("owner_id", "user_account", nullable=True), field("status", 20),
    Column("weekly_minimum", Integer), UniqueConstraint("canonical_name"),
)
user_role = scoped_table(
    "user_role", parent("user_id", "user_account", primary=True),
    parent("role_id", "role", primary=True), composite=True,
)
ip_grant = scoped_table(
    "user_ip_grant", parent("user_id", "user_account", primary=True),
    parent("ip_id", "ip_account", primary=True), composite=True,
)
platform_account = scoped_table(
    "platform_account", parent("ip_id", "ip_account"), field("platform", 24),
    field("handle", 150), Column("active", Boolean, nullable=False), UniqueConstraint("platform", "handle"),
)
benchmark_account = scoped_table(
    "benchmark_account", field("platform", 24), field("name", 150), Column("follower_count", BigInteger),
    Column("direction", Text), Column("notes", Text), parent("maintainer_id", "user_account"),
    field("source", 16),
)
benchmark_video = scoped_table(
    "benchmark_video", parent("account_id", "benchmark_account"), field("url", 2048),
    Column("views", BigInteger), Column("likes", BigInteger), Column("comments", BigInteger),
    Column("collected_at", DateTime, nullable=False), field("source", 16),
)
analysis = scoped_table(
    "benchmark_analysis", parent("video_id", "benchmark_video"), parent("target_ip_id", "ip_account"),
    parent("author_id", "user_account"), field("hook_type", 80), Column("structure", JSON, nullable=False),
    Column("tempo", Text, nullable=False), Column("conversion_action", Text, nullable=False),
    Column("conclusion", Text, nullable=False),
)
topic = scoped_table(
    "topic", parent("analysis_id", "benchmark_analysis"), parent("target_ip_id", "ip_account"),
    field("title", 255), Column("description", Text), field("status", 16),
)
script = scoped_table(
    "script", parent("ip_id", "ip_account"), parent("topic_id", "topic", nullable=True),
    parent("created_by", "user_account"), field("title", 255), Column("draft_content", JSON, nullable=False),
    field("status", 24), Column("current_version_no", Integer), Column("revision", Integer, nullable=False),
)
version = scoped_table(
    "script_version", parent("script_id", "script"), Column("version_no", Integer, nullable=False),
    field("title", 255), Column("content", JSON, nullable=False), parent("submitted_by", "user_account"),
    Column("submitted_at", DateTime, nullable=False), UniqueConstraint("script_id", "version_no"),
)
review = scoped_table(
    "script_review", parent("script_id", "script"), parent("version_id", "script_version"),
    parent("actor_id", "user_account"), field("from_status", 24), field("to_status", 24),
    field("action", 24), Column("reason", Text),
)
material = scoped_table(
    "material", parent("ip_id", "ip_account"), field("kind", 16), field("filename", 255),
    field("mime", 100), Column("bytes", BigInteger), field("provider", 24),
    field("object_key", 512, nullable=True), field("processing_state", 24),
    Column("archived_at", DateTime),
)
material_upload = scoped_table(
    "material_upload", parent("actor_id", "user_account"), parent("ip_id", "ip_account"),
    field("fingerprint", 64), field("kind", 16), field("filename", 255), field("mime", 100),
    Column("size", BigInteger, nullable=False), Column("hashes", JSON, nullable=False),
    Column("tags", JSON, nullable=False), field("multipart_id", 512), field("status", 16),
    Column("expires_at", DateTime, nullable=False),
    UniqueConstraint("actor_id", "ip_id", "kind", "fingerprint", name="uq_material_upload_fingerprint"),
)
material_tag = scoped_table(
    "material_tag_link", parent("material_id", "material", primary=True),
    Column("label", String(50), primary_key=True, index=True), composite=True,
)
script_material = scoped_table(
    "script_material", parent("script_id", "script", primary=True),
    parent("material_id", "material", primary=True), field("usage_position", 120, nullable=True),
    composite=True,
)
version_material = scoped_table(
    "version_material", parent("version_id", "script_version", primary=True),
    parent("material_id", "material", primary=True), field("usage_position", 120, nullable=True),
    composite=True,
)
plan = scoped_table(
    "publish_plan", parent("version_id", "script_version"), parent("ip_id", "ip_account"),
    Column("scheduled_at", DateTime, nullable=False), field("status", 16),
    Column("revision", Integer, nullable=False),
)
video = scoped_table(
    "published_video", parent("plan_id", "publish_plan"), parent("platform_account_id", "platform_account"),
    parent("registered_by", "user_account"), field("url", 2048),
    Column("published_at", DateTime, nullable=False), field("source", 16), UniqueConstraint("plan_id"),
)
metric = scoped_table(
    "video_metric_snapshot", parent("video_id", "published_video"), parent("recorded_by", "user_account"),
    Column("milestone", Integer, nullable=False), Column("observed_at", DateTime, nullable=False),
    Column("views", BigInteger), Column("likes", BigInteger), Column("comments", BigInteger),
    Column("completion_rate", Numeric(6, 5)), field("source", 16),
    UniqueConstraint("video_id", "milestone"), CheckConstraint("milestone IN (1, 3, 7)"),
)
word_set = scoped_table(
    "word_set", Column("version_no", Integer, nullable=False), parent("created_by", "user_account"),
    UniqueConstraint("version_no"),
)
word = scoped_table(
    "forbidden_word", parent("word_set_id", "word_set"), field("term", 160), field("normalized_term", 160),
    field("category", 24), field("risk", 12), field("platform_scope", 16),
    Column("enabled", Boolean, nullable=False, server_default=true()),
    UniqueConstraint("word_set_id", "normalized_term", "platform_scope", name="uq_word_scope"),
)
compliance_check = scoped_table(
    "script_compliance_check",
    Column("script_id", String(36), ForeignKey("script.id"), nullable=False, index=True),
    parent("version_id", "script_version", nullable=True), parent("word_set_id", "word_set"),
    parent("actor_id", "user_account"), Column("draft_revision", Integer, nullable=False),
    field("scope", 16), field("purpose", 16), field("outcome", 16),
    Column("medium_reason", Text), Column("matches", JSON, nullable=False),
)
external_ref = scoped_table(
    "external_ref", field("provider", 24), field("namespace", 128), field("object_type", 24),
    Column("external_id", String(191).with_variant(
        mysql.VARCHAR(191, charset="utf8mb4", collation="utf8mb4_bin"), "mysql"
    ), nullable=False), field("internal_id", 36), field("payload_hash", 64, nullable=True),
    UniqueConstraint("provider", "namespace", "object_type", "external_id", name="uq_external_ref"),
)
audit = scoped_table(
    "audit_log", parent("actor_id", "user_account"), parent("ip_id", "ip_account", nullable=True),
    field("object_type", 32), field("object_id", 128), field("action", 64), field("outcome", 16),
    Column("before_json", JSON), Column("after_json", JSON), Column("reason", Text),
    field("request_id", 64),
)

ad_request = scoped_table(
    "advertising_request", parent("video_id", "published_video"),
    parent("requested_by", "user_account"), UniqueConstraint("video_id"),
)

campaign = scoped_table(
    "ad_campaign", parent("video_id", "published_video"), field("name", 120), field("platform", 20),
    Column("revision", Integer, nullable=False, server_default="1"),
    Column("status", String(16), nullable=False, server_default="active"),
    field("area", 100), Column("budget", Numeric(14, 2), nullable=False),
    Column("starts", Date, nullable=False), Column("ends", Date, nullable=False), UniqueConstraint("name"),
)
spend_batch = scoped_table("spend_batch", parent("actor_id", "user_account"), field("file_hash", 64))
spend = scoped_table(
    "campaign_spend", parent("campaign_id", "ad_campaign"), Column("day", Date, nullable=False, index=True),
    Column("cost", Numeric(14, 2), nullable=False), Column("impressions", Integer, nullable=False),
    Column("clicks", Integer, nullable=False), Column("forms", Integer, nullable=False),
    parent("batch_id", "spend_batch", nullable=True), Column("row_no", Integer),
    Index("uq_spend_batch_row", "batch_id", "row_no", unique=True),
    UniqueConstraint("campaign_id", "day"),
)

spend_correction = scoped_table(
    "spend_correction", parent("spend_id", "campaign_spend"), parent("actor_id", "user_account"),
    Column("revision", Integer, nullable=False), field("reason", 32),
    Column("cost", Numeric(14, 2), nullable=False), Column("impressions", Integer, nullable=False),
    Column("clicks", Integer, nullable=False), Column("forms", Integer, nullable=False),
    UniqueConstraint("spend_id", "revision"),
)

lead = scoped_table(
    "sales_lead", field("phone_digest", 64), Column("details", Text, nullable=False),
    field("stage", 16), Column("valid", Boolean, nullable=False),
    Column("signed_on", Date, index=True), Column("revision", Integer, nullable=False),
    parent("assignee_id", "user_account", nullable=True), Column("signed_revision", Integer),
    Column("due_at", DateTime), Column("reminder_pending", Boolean, server_default=false(), nullable=False),
    UniqueConstraint("phone_digest"),
)
touch = scoped_table(
    "lead_touch", parent("lead_id", "sales_lead"), parent("video_id", "published_video"),
    parent("campaign_id", "ad_campaign", nullable=True), field("source", 16),
    Column("sequence", Integer, nullable=False), Column("day", Date, nullable=False, index=True),
    UniqueConstraint("lead_id", "sequence"),
)
Index("ix_sales_lead_stage_created", lead.c.stage, lead.c.created_at, lead.c.id)
Index("ix_lead_due", lead.c.due_at, lead.c.id)
Index("ix_lead_assignee", lead.c.assignee_id, lead.c.created_at, lead.c.id)
follow = scoped_table(
    "lead_follow", parent("actor_id", "user_account"), parent("lead_id", "sales_lead"),
    Column("revision", Integer, nullable=False), Column("details", Text, nullable=False),
    UniqueConstraint("lead_id", "revision"),
)

Index("ix_touch_history", touch.c.lead_id, touch.c.day, touch.c.sequence)
lead_rotation = Table(
    "lead_key_rotation", metadata, Column("generation", Integer, primary_key=True, autoincrement=False),
    Column("wrapped_index", Text), Column("profiles", Integer, nullable=False),
    Column("followups", Integer, nullable=False),
    Column("created_at", DateTime, server_default=func.now(), nullable=False),
)

model_policy = scoped_table(
    "model_policy", parent("user_id", "user_account"), parent("ip_id", "ip_account"),
    Column("enabled", Boolean, nullable=False), Column("daily_calls", Integer, nullable=False),
    Column("budget_fen", Integer, nullable=False), Column("revision", Integer, nullable=False),
    UniqueConstraint("user_id", "ip_id"),
)
model_call = scoped_table(
    "model_call", parent("policy_id", "model_policy"), parent("topic_id", "topic"),
    parent("script_id", "script", nullable=True), Column("day", Date, nullable=False),
    field("adapter", 32), field("state", 24), Column("cost_fen", Integer, nullable=False),
    Column("input_tokens", Integer), Column("output_tokens", Integer),
    field("reason", 32, nullable=True), Index("ix_model_policy_day", "policy_id", "day"),
)

studio = scoped_table(
    "studio_revision", parent("ip_id", "ip_account"), parent("actor_id", "user_account"),
    Column("revision", Integer, nullable=False), Column("settings", JSON, nullable=False),
    UniqueConstraint("ip_id", "revision"),
)
preflight = scoped_table(
    "preflight_task", parent("user_id", "user_account"), field("session_id", 36),
    field("provider", 16), field("mode", 16), Column("minutes", Integer, nullable=False),
    Column("due_at", DateTime, nullable=False), Column("expires_at", DateTime, nullable=False),
    Column("paused", Boolean, nullable=False), Column("result", JSON),
    field("lease", 36, nullable=True), Column("lease_until", DateTime),
    UniqueConstraint("user_id", "provider"),
)
