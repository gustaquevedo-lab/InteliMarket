from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime
from uuid import UUID


class WhatsAppConfigCreate(BaseModel):
    account_sid: str
    auth_token: str
    phone_number: str
    webhook_url: Optional[str] = None
    enabled: bool = True
    auto_reply: bool = True


class WhatsAppConfigUpdate(BaseModel):
    account_sid: Optional[str] = None
    auth_token: Optional[str] = None
    phone_number: Optional[str] = None
    webhook_url: Optional[str] = None
    enabled: Optional[bool] = None
    auto_reply: Optional[bool] = None


class WhatsAppConfigResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    account_sid: str
    auth_token_masked: str
    phone_number: str
    webhook_url: Optional[str] = None
    enabled: bool
    auto_reply: bool
    created_at: datetime

    @classmethod
    def from_config(cls, config) -> "WhatsAppConfigResponse":
        return cls(
            id=config.id,
            tenant_id=config.tenant_id,
            account_sid=config.account_sid,
            auth_token_masked="****",
            phone_number=config.phone_number,
            webhook_url=config.webhook_url,
            enabled=config.enabled,
            auto_reply=config.auto_reply,
            created_at=config.created_at,
        )


class WhatsAppConversationResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    contact_id: Optional[str] = None
    contact_name: Optional[str] = None
    contact_phone: str
    last_message_at: Optional[datetime] = None
    status: str
    session_state: Optional[str] = "idle"
    session_data: Optional[dict] = None
    last_message_preview: Optional[str] = None
    total_messages: Optional[int] = 0
    created_at: datetime
    
    # Multi-agente e Inboxes
    handling_mode: str = "ai_bot"
    assigned_user_id: Optional[UUID] = None
    assigned_user_name: Optional[str] = None
    department: Optional[str] = "general"
    waiting_since: Optional[datetime] = None
    unread_agent_count: int = 0
    is_ai_typing: bool = False


class WhatsAppMessageResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    conversation_id: UUID
    direction: str
    content: str
    message_id: Optional[str] = None
    media_url: Optional[str] = None
    status: str
    command: Optional[str] = None
    created_at: datetime
    
    # Identidad y multimedia
    sender_type: str = "customer"
    sender_user_id: Optional[UUID] = None
    sender_name: Optional[str] = None
    media_type: Optional[str] = None
    media_filename: Optional[str] = None
    media_size_bytes: Optional[int] = None
    reactions: Optional[dict] = None
    reply_to_message_id: Optional[str] = None
    reply_to_content: Optional[str] = None


class AssignConversationRequest(BaseModel):
    assigned_user_id: Optional[UUID] = None
    department: Optional[str] = None
    internal_note: Optional[str] = None


class SetHandlingModeRequest(BaseModel):
    handling_mode: str = Field(..., description="ai_bot, human_pending, human_active, resolved")


class CreateInternalNoteRequest(BaseModel):
    content: str = Field(..., min_length=1)


class AgentItemResponse(BaseModel):
    id: UUID
    nombre: str
    email: str
    rol: str
    foto_url: Optional[str] = None


class WhatsAppTemplateCreate(BaseModel):
    name: str
    content: str
    tipo: str
    active: bool = True


class WhatsAppTemplateUpdate(BaseModel):
    name: Optional[str] = None
    content: Optional[str] = None
    tipo: Optional[str] = None
    active: Optional[bool] = None


class WhatsAppTemplateResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    name: str
    content: str
    tipo: str
    active: bool
    created_at: datetime


class TwilioWebhook(BaseModel):
    From: str
    To: str
    Body: str
    MessageSid: str
    NumMedia: int = 0
    MediaUrl0: Optional[str] = None
    AccountSid: str


class SendMessageRequest(BaseModel):
    content: str = ""
    media_url: Optional[str] = None


class WhatsAppStats(BaseModel):
    total_conversations: int
    active_today: int
    messages_today: int
    avg_response_time_seconds: Optional[float] = None
    bot_handled: int = 0
    human_handled: int = 0
    avg_response_time_s: float = 0.0
    total_conversations_30d: int = 0


# ═══════════════════════════════════════════════════════════════
# INTELLIZAPP — Campaigns & Automation
# ═══════════════════════════════════════════════════════════════

class CampaignCreate(BaseModel):
    name: str
    description: Optional[str] = None
    tipo: str = "promotion"
    segment_filters: Optional[dict] = None
    template_id: Optional[str] = None
    message_template: Optional[str] = None
    scheduled_at: Optional[datetime] = None


class CampaignUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    tipo: Optional[str] = None
    segment_filters: Optional[dict] = None
    template_id: Optional[str] = None
    message_template: Optional[str] = None
    scheduled_at: Optional[datetime] = None


class CampaignResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    name: str
    description: Optional[str] = None
    tipo: str
    segment_filters: Optional[dict] = None
    template_id: Optional[UUID] = None
    message_template: Optional[str] = None
    scheduled_at: Optional[datetime] = None
    sent_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    status: str
    total_recipients: int
    sent_count: int
    delivered_count: int
    read_count: int
    replied_count: int
    created_at: datetime
    updated_at: datetime


class CampaignRecipientResponse(BaseModel):
    id: UUID
    campaign_id: UUID
    tenant_id: UUID
    customer_id: Optional[UUID] = None
    contact_phone: str
    contact_name: Optional[str] = None
    status: str
    error_message: Optional[str] = None
    sent_at: Optional[datetime] = None
    delivered_at: Optional[datetime] = None
    read_at: Optional[datetime] = None
    replied_at: Optional[datetime] = None
    created_at: datetime


class AutomationRuleCreate(BaseModel):
    name: str
    trigger_event: str
    conditions: Optional[dict] = None
    template_id: Optional[str] = None
    message_template: Optional[str] = None
    delay_minutes: int = 0
    active: bool = True


class AutomationRuleUpdate(BaseModel):
    name: Optional[str] = None
    conditions: Optional[dict] = None
    template_id: Optional[str] = None
    message_template: Optional[str] = None
    delay_minutes: Optional[int] = None
    active: Optional[bool] = None


class AutomationRuleResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    name: str
    trigger_event: str
    conditions: Optional[dict] = None
    template_id: Optional[UUID] = None
    message_template: Optional[str] = None
    delay_minutes: int
    active: bool
    created_at: datetime
    updated_at: datetime


class AITrainingExampleCreate(BaseModel):
    categoria: str = "general"
    mensaje_usuario: str
    respuesta_ideal: str
    directiva_asociada: Optional[str] = None
    activo: bool = True
    origen: str = "manual_admin"


class AITrainingExampleUpdate(BaseModel):
    categoria: Optional[str] = None
    mensaje_usuario: Optional[str] = None
    respuesta_ideal: Optional[str] = None
    directiva_asociada: Optional[str] = None
    activo: Optional[bool] = None


class AITrainingExampleResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    company_id: Optional[UUID] = None
    categoria: str
    mensaje_usuario: str
    respuesta_ideal: str
    directiva_asociada: Optional[str] = None
    activo: bool
    origen: str
    created_at: datetime
    updated_at: Optional[datetime] = None


class AITrainingSimulateRequest(BaseModel):
    message: str
    persona: str = "paraguay"  # paraguay, brasil, extraclub, reclamante
    conversation_history: Optional[list] = None
    custom_instructions: Optional[str] = None
    emphasis_promotions: Optional[str] = None


class AITrainingSimulateResponse(BaseModel):
    text: str
    latency_ms: int
    model: str = "qwen3:4b"
    tools_called: list = []
    tools_trace: list = []
    guardrails_passed: bool = True
    guardrails_notes: Optional[str] = None
    pdf_generated: bool = False
    pdf_base64: Optional[str] = None
    pdf_filename: Optional[str] = None
    order_code: Optional[str] = None
    persona: Optional[str] = None


class UltimaVentaItem(BaseModel):
    fecha: str
    numero: str
    tipo_comprobante: str
    total: int
    saldo: int


class CustomerProfileResponse(BaseModel):
    linked: bool
    customer_id: Optional[str] = None
    razon_social: Optional[str] = None
    ci: Optional[str] = None
    ruc: Optional[str] = None
    ciudad: Optional[str] = None
    telefono: Optional[str] = None
    limite_credito: Optional[int] = None
    extra_club_numero: Optional[str] = None
    extra_club_puntos: Optional[int] = None
    extra_club_puntos_por_vencer: Optional[int] = None
    extra_club_is_member: Optional[bool] = None
    deuda_total: Optional[int] = None
    ultimas_ventas: Optional[list[UltimaVentaItem]] = None

