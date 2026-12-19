"""Agent Studio + Voice Studio: AI agents (with prompt versions), saved voices, sound library."""

import uuid

from sqlalchemy import JSON, Boolean, ForeignKey, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, OrgScoped, TimestampMixin


class Agent(IdMixin, TimestampMixin, OrgScoped, Base):
    """One AI teammate (SDR, receptionist, ...). Every field is editable in Agent Studio."""

    __tablename__ = "agents"
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(32), default="sdr")  # sdr | bdr | am | receptionist | custom
    persona: Mapped[str] = mapped_column(Text, default="")
    greeting: Mapped[str] = mapped_column(Text, default="")
    goals: Mapped[str] = mapped_column(Text, default="")
    instructions: Mapped[str] = mapped_column(Text, default="")
    # Ordered: the first language is used to open the call; the agent switches if the caller does.
    languages: Mapped[list] = mapped_column(JSON, default=lambda: ["ar", "en"])
    objections: Mapped[list] = mapped_column(JSON, default=list)  # [{"objection": "...", "answer": "..."}]
    polite_close: Mapped[str] = mapped_column(Text, default="")
    disclosure_line: Mapped[str] = mapped_column(Text, default="")
    recording_line: Mapped[str] = mapped_column(Text, default="")
    # Knowledge docs this agent may use. Empty list = all of the org's knowledge.
    knowledge_doc_ids: Mapped[list] = mapped_column(JSON, default=list)
    # Behaviour switches.
    ai_disclosure: Mapped[bool] = mapped_column(Boolean, default=True)
    recording_notice: Mapped[bool] = mapped_column(Boolean, default=True)
    dialect_mirror: Mapped[bool] = mapped_column(Boolean, default=False)
    wait_for_callee: Mapped[bool] = mapped_column(Boolean, default=True)
    barge_in: Mapped[bool] = mapped_column(Boolean, default=True)
    fillers: Mapped[bool] = mapped_column(Boolean, default=True)
    filler_phrases: Mapped[list] = mapped_column(JSON, default=list)  # empty = built-in natural fillers
    silence_timeout_s: Mapped[int] = mapped_column(Integer, default=7)
    max_silence_prompts: Mapped[int] = mapped_column(Integer, default=2)
    # {"mode": "auto|realtime|pipeline", "realtime_provider", "realtime_voice", "tts_provider",
    #  "tts_voice", "fallback_voices": {provider: voice_id}, "speed", "llm_model"}
    voice: Mapped[dict] = mapped_column(JSON, default=dict)
    # {"hold": sound_id, "thinking": ..., "ambience": ..., "greeting": ..., "closing": ...,
    #  "ambience_volume": 0.15}
    sounds: Mapped[dict] = mapped_column(JSON, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)


class AgentVersion(IdMixin, TimestampMixin, OrgScoped, Base):
    """Immutable snapshot of an agent's prompt + behaviour each time it changes."""

    __tablename__ = "agent_versions"
    __table_args__ = (UniqueConstraint("agent_id", "version", name="uq_agent_versions_agent_version"),)
    agent_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("agents.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    note: Mapped[str] = mapped_column(String(200), default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class Voice(IdMixin, TimestampMixin, OrgScoped, Base):
    """A voice saved to the org's library: a provider's stock voice or a cloned one."""

    __tablename__ = "voices"
    name: Mapped[str] = mapped_column(String(120))
    provider: Mapped[str] = mapped_column(String(32))
    provider_voice_id: Mapped[str] = mapped_column(String(200), default="")
    kind: Mapped[str] = mapped_column(String(16), default="stock")  # stock | clone
    language: Mapped[str] = mapped_column(String(16), default="ar")
    status: Mapped[str] = mapped_column(String(16), default="ready")  # ready | failed
    sample_path: Mapped[str] = mapped_column(String(500), default="")
    meta: Mapped[dict] = mapped_column(JSON, default=dict)


class SoundAsset(IdMixin, TimestampMixin, OrgScoped, Base):
    """Uploaded MP3/WAV: hold music, thinking sound, background ambience, greeting jingle."""

    __tablename__ = "sound_assets"
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(
        String(16), default="hold"
    )  # hold | thinking | ambience | greeting | closing
    filename: Mapped[str] = mapped_column(String(300), default="")
    content_type: Mapped[str] = mapped_column(String(64), default="audio/mpeg")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    storage_path: Mapped[str] = mapped_column(String(500), default="")
