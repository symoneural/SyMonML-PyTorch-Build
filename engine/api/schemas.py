"""Pydantic request and message schemas for the SyMoNeuRaL Engine API."""
from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from engine.api.hooks.open_mcp_gateway import normalize_privacy_mode


class ChatMessage(BaseModel):
    role: str
    content: Any


class ChatCompletionRequest(BaseModel):
    model: str | None = None
    messages: list[ChatMessage]
    max_tokens: int = Field(default=1024, ge=1, le=4096)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    top_p: float = Field(default=0.9, ge=0.05, le=1.0)
    stream: bool = False
    backend: str | None = Field(default=None, description="pytorch | cpp (defaults to SYMON_CHAT_DEFAULT_BACKEND)")
    reasoning_enabled: bool | None = Field(default=None, description="Optional explicit thinking toggle for Symon 27B")
    reasoning_effort: str | None = Field(default=None, description="off | moderate | high | ultra")
    studio_mode: str | None = Field(default="chat", description="Optional legacy hint (unified routing ignores mode gating)")
    use_open_mcp: bool | None = Field(default=None, description="Enable/disable keyless Open MCP Gateway (None=auto)")
    mcp_privacy_mode: str | None = Field(default=None, description="standard | direct_web | zero_egress | offline")
    open_mcp_approved: bool = Field(default=False, description="Explicit user approval for gated write/heavy operations")
    idempotency_key: str | None = Field(default=None, max_length=120, description="Optional idempotency key to prevent duplicate charges")
    reasoning: bool | None = Field(default=None, description="Alias for reasoning_enabled")
    open_mcp_enabled: bool | None = Field(default=None, description="Alias for use_open_mcp")
    privacy_mode: str | None = Field(default=None, description="Alias for mcp_privacy_mode")

    @model_validator(mode="after")
    def _normalize_client_aliases(self) -> "ChatCompletionRequest":
        if self.reasoning_enabled is None and self.reasoning is not None:
            self.reasoning_enabled = self.reasoning
        if self.use_open_mcp is None and self.open_mcp_enabled is not None:
            self.use_open_mcp = self.open_mcp_enabled
        if self.mcp_privacy_mode and str(self.mcp_privacy_mode).strip():
            self.mcp_privacy_mode = normalize_privacy_mode(self.mcp_privacy_mode)
        elif self.privacy_mode and str(self.privacy_mode).strip():
            self.mcp_privacy_mode = normalize_privacy_mode(self.privacy_mode)
        else:
            self.mcp_privacy_mode = None
        return self


class LoadModelRequest(BaseModel):
    checkpoint: str


class TeachRequest(BaseModel):
    prompt: str
    desired_response: str
    model_reply: str = ""
    source: str = "portal"
    tags: str = ""
    apply_update: bool = False
    lr: float = Field(default=2e-5, gt=0.0, le=1e-2)
    steps: int = Field(default=2, ge=1, le=8)


class SyncRequest(BaseModel):
    action: str = Field(description="push | pull | verify | list")


class StartTrainingJobRequest(BaseModel):
    job_id: str
    unload_serving_model: bool = True
    confirm_long_run: bool = False


class LoginRequest(BaseModel):
    email: str
    password: str


class SetupPasswordRequest(BaseModel):
    token: str
    new_password: str


class ForgotPasswordRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=200)


class MagicLinkRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=200)
    next_path: str = Field(default="/symonchat/", max_length=200)
    allow_signup: bool = True


class MagicLinkVerifyRequest(BaseModel):
    token: str = Field(..., min_length=16, max_length=256)


class PasskeyRegisterOptionsRequest(BaseModel):
    email: str = Field(default="", max_length=200)


class PasskeyRegisterVerifyRequest(BaseModel):
    credential: dict[str, Any]
    label: str = Field(default="Passkey", max_length=64)


class PasskeyLoginOptionsRequest(BaseModel):
    email: str = Field(default="", max_length=200)


class PasskeyLoginVerifyRequest(BaseModel):
    credential: dict[str, Any]


class GitHubOAuthConfigUpdateRequest(BaseModel):
    client_id: str = Field(default="", max_length=200)
    client_secret: str = Field(default="", max_length=400)
    owner_logins: str = Field(default="", max_length=400)
    public_base_url: str = Field(default="https://symoneural.com", max_length=240)
    clear: bool = False


class GoogleOAuthConfigUpdateRequest(BaseModel):
    client_id: str = Field(default="", max_length=240)
    client_secret: str = Field(default="", max_length=400)
    owner_emails: str = Field(default="", max_length=400)
    public_base_url: str = Field(default="https://symoneural.com", max_length=240)
    clear: bool = False


class MailConfigUpdateRequest(BaseModel):
    provider: str = Field(default="resend", max_length=32)
    resend_api_key: str = Field(default="", max_length=400)
    smtp_host: str = Field(default="", max_length=240)
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_user: str = Field(default="", max_length=240)
    smtp_password: str = Field(default="", max_length=400)
    smtp_tls: str = Field(default="starttls", max_length=16)
    mail_from: str = Field(default="SyMoNeuRaL <no-reply@symoneural.com>", max_length=240)
    support_email: str = Field(default="support@symoneural.com", max_length=200)
    public_base_url: str = Field(default="https://symoneural.com", max_length=240)
    clear: bool = False


class MailTestRequest(BaseModel):
    to_email: str = Field(default="", max_length=200)


class ChangePasswordRequest(BaseModel):
    current_password: str = ""
    new_password: str


class CreateUserRequest(BaseModel):
    email: str
    role: str = "member"
    password: str | None = None


class UpdateUserRequest(BaseModel):
    role: str | None = None
    active: bool | None = None


class CreateRouteRequest(BaseModel):
    slug: str
    name: str
    target_url: str = ""
    is_public: bool = False
    description: str = ""


class UpdateRouteRequest(BaseModel):
    name: str | None = None
    target_url: str | None = None
    is_public: bool | None = None
    description: str | None = None


class SetAccessRequest(BaseModel):
    user_id: int
    route_id: int
    allowed: bool


class RouteAccessChange(BaseModel):
    route_id: int
    allowed: bool
    expected_allowed: bool


class ApplyRouteAccessRequest(BaseModel):
    user_id: int
    changes: list[RouteAccessChange] = Field(min_length=1, max_length=100)


class RegisterRequest(BaseModel):
    email: str
    password: str


class CreateApiTokenRequest(BaseModel):
    user_id: int
    label: str = "symontraining-control"
    scope: str = "symontraining"


class CheckoutRequest(BaseModel):
    pack_id: str = Field(description="starter | pro | power | pro_monthly")


class VerifyCheckoutRequest(BaseModel):
    session_id: str = Field(min_length=6, max_length=200)


class AdminGrantTokensRequest(BaseModel):
    user_id: int
    tokens: int = Field(gt=0, le=50_000_000)
    note: str = "Admin complimentary grant"


class ImageGenerateRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=600)
    size: int = Field(default=768, ge=256, le=1024, multiple_of=64)
    steps: int = Field(default=10, ge=4, le=28)
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)
    idempotency_key: str | None = Field(default=None, max_length=120)


class CreateCustomerTokenRequest(BaseModel):
    label: str = Field(default="Symon API Key", min_length=1, max_length=64)


class DotUpdateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=60)
    color: str | None = Field(default=None, max_length=24)
    persona: str | None = Field(default=None, max_length=500)
    proactive_enabled: bool | None = None
    interval_minutes: int | None = Field(default=None, ge=5, le=1440)


class DotCreateTaskRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    instructions: str = Field(..., min_length=1, max_length=1200)
    target_url: str = Field(default="", max_length=300)
    cadence_minutes: int = Field(default=60, ge=5, le=1440)


class DotTaskPatchRequest(BaseModel):
    status: str = Field(..., min_length=1, max_length=24)


class DotApprovalDecisionRequest(BaseModel):
    decision: str = Field(..., min_length=1, max_length=24)


class DotTickRequest(BaseModel):
    task_id: int | None = None
    prompt: str = Field(default="", max_length=1200)


class CommercialInquiryRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    email: str = Field(..., min_length=3, max_length=160)
    company: str = Field(default="", max_length=120)
    tier: str = Field(default="Private Compute Appliance ($500–$2,500)", max_length=120)
    notes: str = Field(default="", max_length=1500)


class FeedbackOrganizeRequest(BaseModel):
    text: str = Field(default="", max_length=4200)
    category_hint: str = Field(default="", max_length=40)
    conversation_title: str = Field(default="", max_length=160)


class FeedbackSubmitRequest(BaseModel):
    category: str = Field(..., min_length=1, max_length=40)
    title: str = Field(..., min_length=1, max_length=160)
    description: str = Field(..., min_length=1, max_length=4000)
    conversation_consent: bool = Field(default=False)
    conversation_id: str = Field(default="", max_length=80)
    conversation_title: str = Field(default="", max_length=160)
    conversation_excerpt: str = Field(default="", max_length=3200)
    source: str = Field(default="chat_suggest", max_length=40)
    idempotency_key: str = Field(default="", max_length=120)


class AdminFeedbackUpdateRequest(BaseModel):
    status: str | None = Field(default=None, max_length=40)
    admin_note: str | None = Field(default=None, max_length=2000)


class BackupRunRequest(BaseModel):
    label: str = "manual"
    sync_minio: bool = False


class BackupVerifyRequest(BaseModel):
    snapshot_id: str | None = None


class AdminCustomerChatSwitchRequest(BaseModel):
    enabled: bool
    note: str = ""


class AdminModelActivationRequest(BaseModel):
    enabled: bool
    note: str = ""


class AdminTransportRequest(BaseModel):
    mode: str = Field(description="stdio | uds | http")


class OpenMcpServerUpdateRequest(BaseModel):
    enabled: bool | None = None
    categories: list[str] | None = None
    rate_limit_rpm: int | None = Field(default=None, ge=1, le=600)
    cache_ttl_sec: int | None = Field(default=None, ge=0, le=86400)
    timeout_sec: int | None = Field(default=None, ge=2, le=60)


class CustomMcpServerCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=200)
    url: str = Field(min_length=8, max_length=500)
    consent: bool = False


class CustomMcpServerUpdateRequest(BaseModel):
    enabled: bool


class CustomMcpPreviewRequest(BaseModel):
    service: str = Field(default="", max_length=80)
    url: str = Field(default="", max_length=500)


class OpenMcpBudgetUpdateRequest(BaseModel):
    max_calls_per_turn: int | None = Field(default=None, ge=1, le=12)
    max_exposed_tools: int | None = Field(default=None, ge=1, le=20)
    max_chars_per_tool_result: int | None = Field(default=None, ge=300, le=12000)
    max_total_evidence_chars: int | None = Field(default=None, ge=600, le=24000)


class ApiInputPromptRequest(BaseModel):
    messages: list[ChatMessage]
    model: str | None = None
    max_tokens: int = Field(default=256, ge=1, le=2048)


class IdeDispatchRequest(BaseModel):
    prompt: str = Field(default="", max_length=4000)
    conversation_id: str = Field(default="", max_length=128)
    mode: str = Field(default="accept-edits", max_length=24)
    attachment_ids: list[str] = Field(default_factory=list, max_length=6)


class IdeAttachmentUploadRequest(BaseModel):
    """Owner-only base64 payload for SymonControl IDE attachment uploads."""

    filename: str = Field(..., min_length=1, max_length=160)
    mime_type: str = Field(default="application/octet-stream", max_length=128)
    data_base64: str = Field(..., min_length=1, max_length=29_000_000)


_SWARMS_AGENT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,119}$")


class SwarmsRunCreateRequest(BaseModel):
    """Validated payload to start a Swarms agent run (model selection is strictly server-side)."""

    model_config = ConfigDict(extra="forbid")

    task: str = Field(..., min_length=1, max_length=16_000)
    agent_name: str = Field(default="symon-swarms-agent", min_length=1, max_length=120)
    agent_description: str = Field(default="", max_length=500)
    system_prompt: str = Field(default="", max_length=8_000)
    wait: bool = Field(
        default=False,
        description="Wait for run completion off the event loop (200) instead of returning queued immediately (202).",
    )

    @field_validator("task")
    @classmethod
    def _validate_task(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("task must not be blank.")
        return cleaned

    @field_validator("agent_name")
    @classmethod
    def _validate_agent_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or not _SWARMS_AGENT_NAME_RE.match(cleaned):
            raise ValueError(
                "agent_name must start with an alphanumeric character and use only letters, digits, spaces, '.', '_', or '-'."
            )
        return cleaned

    @field_validator("agent_description", "system_prompt")
    @classmethod
    def _strip_optional_text(cls, value: str) -> str:
        return value.strip()


class OAuthExchangeRequest(BaseModel):
    """Single-use native-app OAuth exchange code payload."""

    code: str = Field(..., min_length=16, max_length=256)


class SwarmsRunResponse(BaseModel):
    """Public response representation of a persisted Swarms agent run."""

    ok: bool = True
    id: str
    task: str
    agent_name: str
    model_name: str
    status: str
    result: str | None = None
    error_message: str | None = None
    created_at: str | None = None
    started_at: str | None = None
    completed_at: str | None = None
    updated_at: str | None = None
