from sqlalchemy import Column, String, Boolean, DateTime, Text, BigInteger, Integer, Enum as SAEnum, ForeignKey, Index
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func
import enum

from api.src.db import Base
from api.src.tenants.models import Tenant  # noqa: F401


class ConversationStatus(str, enum.Enum):
    active = "active"
    archived = "archived"


class MessageDirection(str, enum.Enum):
    inbound = "inbound"
    outbound = "outbound"


class MessageStatus(str, enum.Enum):
    queued = "queued"
    sent = "sent"
    delivered = "delivered"
    read = "read"
    failed = "failed"


class TemplateTipo(str, enum.Enum):
    welcome = "welcome"
    order_status = "order_status"
    stock_alert = "stock_alert"
    promotion = "promotion"
    reminder = "reminder"
    custom = "custom"


class CampaignStatus(str, enum.Enum):
    draft = "draft"
    scheduled = "scheduled"
    sending = "sending"
    completed = "completed"
    cancelled = "cancelled"


class CampaignRecipientStatus(str, enum.Enum):
    pending = "pending"
    sent = "sent"
    delivered = "delivered"
    read = "read"
    replied = "replied"
    failed = "failed"


class AutomationTriggerEvent(str, enum.Enum):
    sale_created = "sale.created"
    sale_paid = "sale.paid"
    sale_cancelled = "sale.cancelled"
    delivery_assigned = "delivery.assigned"
    delivery_in_transit = "delivery.in_transit"
    delivery_delivered = "delivery.delivered"
    delivery_failed = "delivery.failed"
    payment_received = "payment.received"
    payment_overdue = "payment.overdue"
    customer_inactive_30d = "customer.inactive_30d"
    customer_inactive_60d = "customer.inactive_60d"
    customer_inactive_90d = "customer.inactive_90d"
    stock_below_minimum = "stock.below_minimum"
    contract_expiring = "contract.expiring"


class WhatsAppConfig(Base):
    __tablename__ = "whatsapp_configs"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    account_sid = Column(String(100), nullable=False)
    auth_token = Column(Text, nullable=False)
    phone_number = Column(String(30), nullable=False)
    webhook_url = Column(Text)
    enabled = Column(Boolean, default=True, server_default="true")
    auto_reply = Column(Boolean, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("ix_whatsapp_configs_tenant_id", "tenant_id"),
    )


class WhatsAppConversation(Base):
    __tablename__ = "whatsapp_conversations"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    contact_id = Column(String(100))
    contact_name = Column(String(200))
    contact_phone = Column(String(30), nullable=False)
    last_message_at = Column(DateTime(timezone=True))
    status = Column(String(20), default="active", server_default="active")
    session_state = Column(String(50), default="idle", server_default="idle", comment="Chatbot state: idle, menu_main, menu_products, etc.")
    session_data = Column(JSONB, comment="Additional session data (selected product, order context, etc.)")
    
    # Soporte Multi-Agente e Inbox
    handling_mode = Column(String(30), default="ai_bot", server_default="ai_bot", index=True, comment="ai_bot, human_pending, human_active, resolved")
    assigned_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    assigned_user_name = Column(String(150), nullable=True)
    department = Column(String(50), default="general", server_default="general", index=True, comment="ventas, envios, cajas, atencion, general")
    waiting_since = Column(DateTime(timezone=True), nullable=True, index=True)
    unread_agent_count = Column(Integer, default=0, server_default="0")
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_whatsapp_conversations_tenant_id", "tenant_id"),
        Index("ix_whatsapp_conversations_contact_phone", "contact_phone"),
        Index("ix_whatsapp_conversations_status", "status"),
        Index("ix_whatsapp_conversations_handling_mode", "handling_mode"),
        Index("ix_whatsapp_conversations_assigned_user", "assigned_user_id"),
        Index("ix_whatsapp_conversations_department", "department"),
    )


class WhatsAppMessage(Base):
    __tablename__ = "whatsapp_messages"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    conversation_id = Column(UUID(as_uuid=True), ForeignKey("whatsapp_conversations.id", ondelete="CASCADE"), nullable=False)
    direction = Column(String(20), nullable=False)
    content = Column(Text, nullable=False)
    message_id = Column(String(100))
    media_url = Column(Text)
    status = Column(String(20), default="queued", server_default="queued")
    command = Column(String(50))
    
    # Identidad del emisor y tipo de mensaje
    sender_type = Column(String(30), default="customer", server_default="customer", index=True, comment="customer, bot, agent, system, internal_note")
    sender_user_id = Column(UUID(as_uuid=True), nullable=True)
    sender_name = Column(String(150), nullable=True)
    
    # Metadatos multimedia enriquecidos
    media_type = Column(String(30), nullable=True, index=True, comment="image, audio, video, document, sticker, location")
    media_filename = Column(String(255), nullable=True)
    media_size_bytes = Column(BigInteger, nullable=True)

    # Reacciones y respuestas citadas
    reactions = Column(JSONB, default=dict, server_default="{}")
    reply_to_message_id = Column(String(100), nullable=True)
    reply_to_content = Column(Text, nullable=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_whatsapp_messages_tenant_id", "tenant_id"),
        Index("ix_whatsapp_messages_conversation_id", "conversation_id"),
        Index("ix_whatsapp_messages_direction", "direction"),
        Index("ix_whatsapp_messages_created_at", "created_at"),
        Index("ix_whatsapp_messages_sender_type", "sender_type"),
        Index("ix_whatsapp_messages_media_type", "media_type"),
    )


class WhatsAppTemplate(Base):
    __tablename__ = "whatsapp_templates"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    name = Column(String(100), nullable=False)
    content = Column(Text, nullable=False)
    tipo = Column(String(50), nullable=False)
    active = Column(Boolean, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("ix_whatsapp_templates_tenant_id", "tenant_id"),
        Index("ix_whatsapp_templates_tipo", "tipo"),
    )


# ═══════════════════════════════════════════════════════════════
# INTELLIZAPP — Campaign Engine
# ═══════════════════════════════════════════════════════════════

class WhatsAppCampaign(Base):
    """Marketing campaign with scheduled sending to segmented recipients."""
    __tablename__ = "whatsapp_campaigns"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    description = Column(Text)
    tipo = Column(String(30), nullable=False, server_default="promotion")
    # promotion, transactional, newsletter, reminder
    segment_filters = Column(JSONB, comment="JSON: {zona: [...], frecuencia_min: N, producto_comprado: [...], ...}")
    template_id = Column(UUID(as_uuid=True), ForeignKey("whatsapp_templates.id"), nullable=True)
    message_template = Column(Text, comment="Override template content with {VAR} placeholders")
    scheduled_at = Column(DateTime(timezone=True), nullable=True)
    sent_at = Column(DateTime(timezone=True))
    completed_at = Column(DateTime(timezone=True))
    status = Column(String(20), default="draft", server_default="draft", index=True)
    total_recipients = Column(Integer, default=0)
    sent_count = Column(Integer, default=0)
    delivered_count = Column(Integer, default=0)
    read_count = Column(Integer, default=0)
    replied_count = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("ix_whatsapp_campaigns_tenant_status", "tenant_id", "status"),
        Index("ix_whatsapp_campaigns_scheduled", "scheduled_at"),
    )


class WhatsAppCampaignRecipient(Base):
    """Per-recipient tracking within a campaign."""
    __tablename__ = "whatsapp_campaign_recipients"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    campaign_id = Column(UUID(as_uuid=True), ForeignKey("whatsapp_campaigns.id"), nullable=False, index=True)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    customer_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    contact_phone = Column(String(30), nullable=False)
    contact_name = Column(String(200))
    status = Column(String(20), default="pending", server_default="pending", index=True)
    error_message = Column(Text)
    sent_at = Column(DateTime(timezone=True))
    delivered_at = Column(DateTime(timezone=True))
    read_at = Column(DateTime(timezone=True))
    replied_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_wa_campaign_recipients_campaign_status", "campaign_id", "status"),
        Index("ix_wa_campaign_recipients_phone", "contact_phone"),
    )


class WhatsAppAutomationRule(Base):
    """Trigger-based automation: when event X happens, send template Y after Z minutes."""
    __tablename__ = "whatsapp_automation_rules"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    trigger_event = Column(String(50), nullable=False, index=True)
    conditions = Column(JSONB, comment="Additional JSON conditions for trigger")
    template_id = Column(UUID(as_uuid=True), ForeignKey("whatsapp_templates.id"), nullable=True)
    message_template = Column(Text, comment="Override with {VAR} placeholders")
    delay_minutes = Column(Integer, default=0, comment="Delay in minutes before sending")
    active = Column(Boolean, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("ix_wa_automation_rules_tenant_event", "tenant_id", "trigger_event"),
    )


class WhatsAppAITrainingExample(Base):
    """Ejemplos de adiestramiento (Few-Shot Prompting) y feedback para el Agente IA de WhatsApp."""
    __tablename__ = "whatsapp_ai_training_examples"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    company_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    categoria = Column(String(50), nullable=False, default="general", server_default="general", index=True)
    mensaje_usuario = Column(Text, nullable=False)
    respuesta_ideal = Column(Text, nullable=False)
    directiva_asociada = Column(Text, nullable=True)
    activo = Column(Boolean, default=True, server_default="true", index=True)
    origen = Column(String(50), default="manual_admin", server_default="manual_admin")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("ix_wa_ai_training_tenant_cat", "tenant_id", "categoria", "activo"),
    )

