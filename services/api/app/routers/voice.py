"""Voice Studio: voice catalogue across providers, preview, voice cloning, sound library (MP3/WAV)."""

import os
import uuid
from collections.abc import Callable
from datetime import datetime

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.audit import audit
from app.config import get_settings
from app.deps import CanAdmin, CanEdit, CanView, TenantContext
from app.key_manager import (
    PROVIDERS,
    AllProvidersFailed,
    CallResult,
    KeyManager,
    ProviderError,
    provider_health,
)
from app.key_manager import calls as provider_calls
from app.models import ApiKey, SoundAsset, Voice
from app.schemas import ORM, clean
from app.text import Text

router = APIRouter(prefix="/voice", tags=["voice"])

SOUND_KINDS = ("hold", "thinking", "ambience", "greeting", "closing")
MAX_SOUND_MB = 10
MAX_SAMPLE_MB = 10
PREVIEW_TEXT = {
    "ar": "أهلًا وسهلًا! معك المساعد الذكي، كيف أقدر أخدمك اليوم؟",
    "en": "Hi there! This is your AI assistant. How can I help you today?",
}

# Tests replace these with fakes (no network).
TTS_CALL: Callable = provider_calls.tts_once
LIST_CALL: Callable = provider_calls.list_voices
CLONE_CALL: Callable = provider_calls.clone_voice


def sniff_audio(data: bytes) -> str | None:
    """Return a mime type if the bytes look like a supported audio file."""
    if data[:3] == b"ID3" or (len(data) > 1 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0):
        return "audio/mpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav"
    if data[:4] == b"OggS":
        return "audio/ogg"
    if data[4:8] == b"ftyp":
        return "audio/mp4"
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return "audio/webm"
    return None


EXT = {
    "audio/mpeg": ".mp3",
    "audio/wav": ".wav",
    "audio/ogg": ".ogg",
    "audio/mp4": ".m4a",
    "audio/webm": ".webm",
}


def _org_dir(ctx: TenantContext, sub: str) -> str:
    folder = os.path.join(get_settings().upload_dir, str(ctx.org_id), sub)
    os.makedirs(folder, exist_ok=True)
    return folder


async def _read_upload(file: UploadFile, max_mb: int) -> bytes:
    data = await file.read(max_mb * 1024 * 1024 + 1)
    if len(data) > max_mb * 1024 * 1024:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "file_too_large")
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "empty_file")
    return data


def _provider_error(exc: Exception) -> HTTPException:
    if isinstance(exc, AllProvidersFailed):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "no_key_for_provider")
    if isinstance(exc, ProviderError) and exc.kind == "unsupported":
        return HTTPException(status.HTTP_501_NOT_IMPLEMENTED, "provider_preview_unsupported")
    return HTTPException(status.HTTP_502_BAD_GATEWAY, "provider_rejected")


# ---------------------------------------------------------------- catalogue
@router.get("/catalog")
def catalog(ctx: TenantContext = CanView) -> list[dict]:
    keys = ctx.db.execute(select(ApiKey)).scalars().all()
    by_provider: dict[str, list[ApiKey]] = {}
    for k in keys:
        by_provider.setdefault(k.provider, []).append(k)
    out = []
    for p in PROVIDERS.values():
        caps = [c for c in p.capabilities if c in ("realtime", "tts")]
        if not caps:
            continue
        out.append(
            {
                "provider": p.key,
                "name": p.name,
                "capabilities": caps,
                "keys": len(by_provider.get(p.key, [])),
                "health": provider_health(by_provider.get(p.key, [])),
                "stock_voices": provider_calls.STOCK_VOICES.get(p.key, []),
                "can_list": p.key in ("elevenlabs", "cartesia", "fish", "azure"),
                "can_clone": p.key in provider_calls.CLONE_PROVIDERS,
                "can_preview": p.note != "stub",
                "preview": p.note == "stub",
                "offline_preview": offline_voices(),
            }
        )
    return out


@router.get("/providers/{provider}/voices")
def provider_voices(provider: str, ctx: TenantContext = CanView) -> list[dict]:
    info = PROVIDERS.get(provider)
    if info is None or not ({"tts", "realtime"} & set(info.capabilities)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    if provider not in ("elevenlabs", "cartesia", "fish", "azure"):
        return provider_calls.STOCK_VOICES.get(provider, [])

    def call(p: str, key: str, config: dict) -> CallResult:
        return CallResult(value=LIST_CALL(p, key, config))

    try:
        result = KeyManager(ctx.db).run("tts", call, operation="list_voices", providers=[provider])
    except (AllProvidersFailed, ProviderError) as exc:
        raise _provider_error(exc) from exc
    return list(result.value)[:300]  # type: ignore[arg-type]


class PreviewIn(BaseModel):
    provider: str
    voice_id: str = Field(min_length=1, max_length=200)
    text: str = Field(default="", max_length=300)
    speed: float = Field(default=1.0, ge=0.5, le=2.0)


def offline_voices() -> bool:
    """VOICE_PROVIDERS=local: no AI keys needed to try the product (previews are a stand-in tone)."""
    return get_settings().voice_providers.strip().lower() == "local"


def speechlike_wav(text: str, rate: int = 16000) -> bytes:
    """A short speech-shaped tone (voiced syllables, pitch glide) as WAV; its length follows the text."""
    import io
    import math
    import struct
    import wave

    syllables = max(1, min(60, math.ceil(len("".join(text.split())) / 2.4)))
    frames = bytearray()
    for i in range(syllables):
        n = int(rate * (0.14 + 0.03 * (i % 3)))
        f0 = 150 + 45 * math.sin(i / 2.0)
        for j in range(n):
            t = j / rate
            env = math.sin(math.pi * j / n) ** 0.7
            v = sum((0.6 / k) * math.sin(2 * math.pi * f0 * k * t) for k in (1, 2, 3)) * env * 9000
            frames += struct.pack("<h", max(-32768, min(32767, int(v))))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return buf.getvalue()


@router.post("/preview")
def preview(body: PreviewIn, ctx: TenantContext = CanEdit) -> Response:
    """Speak a short sentence with one voice. Uses that provider's keys (with key rotation)."""
    info = PROVIDERS.get(body.provider)
    if info is None or not ({"tts", "realtime"} & set(info.capabilities)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_provider")
    text = clean(body.text) or PREVIEW_TEXT.get(ctx.org.locale, PREVIEW_TEXT["ar"])
    if offline_voices():
        return Response(
            content=speechlike_wav(text), media_type="audio/wav", headers={"Cache-Control": "no-store"}
        )

    def call(p: str, key: str, config: dict) -> CallResult:
        audio, mime = TTS_CALL(p, key, config, text, body.voice_id, body.speed)
        return CallResult(value=(audio, mime), units=len(text), unit_type="chars")

    try:
        result = KeyManager(ctx.db).run("tts", call, operation="voice_preview", providers=[body.provider])
    except (AllProvidersFailed, ProviderError) as exc:
        raise _provider_error(exc) from exc
    audio, mime = result.value  # type: ignore[misc]
    return Response(content=audio, media_type=mime, headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------- saved voices (library)
class VoiceIn(BaseModel):
    name: Text = Field(min_length=1, max_length=120)
    provider: str
    provider_voice_id: str = Field(min_length=1, max_length=200)
    language: str = Field(default="ar", max_length=16)


class VoicePatch(BaseModel):
    name: Text | None = Field(default=None, min_length=1, max_length=120)
    language: str | None = Field(default=None, max_length=16)


class VoiceOut(ORM):
    id: uuid.UUID
    name: str
    provider: str
    provider_voice_id: str
    kind: str
    language: str
    status: str
    meta: dict
    created_at: datetime
    has_sample: bool = False


def _voice_out(v: Voice) -> VoiceOut:
    out = VoiceOut.model_validate(v)
    out.has_sample = bool(v.sample_path)
    return out


@router.get("/voices", response_model=list[VoiceOut])
def list_voices(ctx: TenantContext = CanView):
    return [_voice_out(v) for v in ctx.db.execute(select(Voice).order_by(Voice.created_at.desc())).scalars()]


@router.post("/voices", response_model=VoiceOut, status_code=201)
def save_voice(body: VoiceIn, ctx: TenantContext = CanAdmin):
    info = PROVIDERS.get(body.provider)
    if info is None or not ({"tts", "realtime"} & set(info.capabilities)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_provider")
    voice = Voice(
        name=clean(body.name) or body.provider_voice_id,
        provider=body.provider,
        provider_voice_id=body.provider_voice_id.strip(),
        language=clean(body.language) or "ar",
        kind="stock",
    )
    ctx.db.add(voice)
    ctx.db.flush()
    audit(ctx.db, ctx, "voice.saved", "voice", voice.id, provider=body.provider)
    ctx.db.commit()
    return _voice_out(voice)


@router.patch("/voices/{voice_id}", response_model=VoiceOut)
def update_voice(voice_id: uuid.UUID, body: VoicePatch, ctx: TenantContext = CanAdmin):
    voice = ctx.db.get(Voice, voice_id)
    if voice is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    if body.name is not None:
        voice.name = clean(body.name) or voice.name
    if body.language is not None:
        voice.language = clean(body.language) or voice.language
    ctx.db.commit()
    return _voice_out(voice)


@router.delete("/voices/{voice_id}", status_code=204)
def delete_voice(voice_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    voice = ctx.db.get(Voice, voice_id)
    if voice is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    path = voice.sample_path
    ctx.db.delete(voice)
    audit(ctx.db, ctx, "voice.deleted", "voice", voice_id)
    ctx.db.commit()
    if path and os.path.isfile(path):
        os.remove(path)
    return Response(status_code=204)


@router.get("/voices/{voice_id}/sample")
def voice_sample(voice_id: uuid.UUID, ctx: TenantContext = CanView):
    voice = ctx.db.get(Voice, voice_id)
    if voice is None or not voice.sample_path or not os.path.isfile(voice.sample_path):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return FileResponse(voice.sample_path, media_type=voice.meta.get("sample_mime", "audio/mpeg"))


@router.post("/clone", response_model=VoiceOut, status_code=201)
async def clone_voice(
    file: UploadFile = File(...),
    name: str = Form(..., min_length=1, max_length=120),
    provider: str = Form(...),
    language: str = Form("ar", max_length=16),
    consent: bool = Form(False),
    ctx: TenantContext = CanAdmin,
):
    """Clone a voice from a 10-60 s sample. The uploader must confirm they have the speaker's permission."""
    if provider not in provider_calls.CLONE_PROVIDERS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "clone_not_supported")
    name = name.strip()
    if not name:  # a name of only spaces is no name
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "name_required")
    if not consent:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "clone_consent_required")
    data = await _read_upload(file, MAX_SAMPLE_MB)
    mime = sniff_audio(data)
    if mime is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unsupported_audio")
    seconds = provider_calls.wav_duration_seconds(data)
    if seconds is not None and not 5 <= seconds <= 120:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "sample_length")
    voice = Voice(
        id=uuid.uuid4(),
        name=clean(name) or "Voice",
        provider=provider,
        kind="clone",
        language=clean(language) or "ar",
        meta={
            "consent": True,
            "consented_by": str(ctx.user.id),
            "sample_mime": mime,
            "sample_seconds": seconds,
        },
    )
    voice.sample_path = os.path.join(_org_dir(ctx, "voices"), f"{voice.id}{EXT[mime]}")
    with open(voice.sample_path, "wb") as fh:
        fh.write(data)

    def call(p: str, key: str, config: dict) -> CallResult:
        return CallResult(
            value=CLONE_CALL(p, key, config, voice.name, data, f"sample{EXT[mime]}", mime, voice.language)
        )

    try:
        result = KeyManager(ctx.db).run("tts", call, operation="voice_clone", providers=[provider])
    except (AllProvidersFailed, ProviderError) as exc:
        os.remove(voice.sample_path)
        raise _provider_error(exc) from exc
    voice.provider_voice_id = str(result.value)
    voice.status = "ready"
    ctx.db.add(voice)
    ctx.db.flush()
    audit(ctx.db, ctx, "voice.cloned", "voice", voice.id, provider=provider)
    ctx.db.commit()
    return _voice_out(voice)


# ---------------------------------------------------------------- sound library
class SoundOut(ORM):
    id: uuid.UUID
    name: str
    kind: str
    filename: str
    content_type: str
    size_bytes: int
    created_at: datetime


class SoundPatch(BaseModel):
    name: Text | None = Field(default=None, min_length=1, max_length=200)
    kind: str | None = None


@router.get("/sounds", response_model=list[SoundOut])
def list_sounds(ctx: TenantContext = CanView):
    return ctx.db.execute(select(SoundAsset).order_by(SoundAsset.kind, SoundAsset.created_at)).scalars().all()


@router.post("/sounds", response_model=SoundOut, status_code=201)
async def upload_sound(
    file: UploadFile = File(...),
    kind: str = Form("hold"),
    name: str = Form("", max_length=200),
    ctx: TenantContext = CanAdmin,
):
    if kind not in SOUND_KINDS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_sound_kind")
    data = await _read_upload(file, MAX_SOUND_MB)
    mime = sniff_audio(data)
    if mime not in ("audio/mpeg", "audio/wav", "audio/ogg", "audio/mp4"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unsupported_audio")
    filename = os.path.basename(file.filename or "sound")[:200]
    sound = SoundAsset(
        id=uuid.uuid4(),
        name=clean(name) or os.path.splitext(filename)[0] or kind,
        kind=kind,
        filename=filename,
        content_type=mime,
        size_bytes=len(data),
    )
    sound.storage_path = os.path.join(_org_dir(ctx, "sounds"), f"{sound.id}{EXT[mime]}")
    with open(sound.storage_path, "wb") as fh:
        fh.write(data)
    ctx.db.add(sound)
    ctx.db.flush()
    audit(ctx.db, ctx, "sound.uploaded", "sound_asset", sound.id, kind=kind)
    ctx.db.commit()
    return sound


@router.patch("/sounds/{sound_id}", response_model=SoundOut)
def update_sound(sound_id: uuid.UUID, body: SoundPatch, ctx: TenantContext = CanAdmin):
    sound = ctx.db.get(SoundAsset, sound_id)
    if sound is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    if body.kind is not None:
        if body.kind not in SOUND_KINDS:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_sound_kind")
        sound.kind = body.kind
    if body.name is not None:
        sound.name = clean(body.name) or sound.name
    ctx.db.commit()
    return sound


@router.delete("/sounds/{sound_id}", status_code=204)
def delete_sound(sound_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    sound = ctx.db.get(SoundAsset, sound_id)
    if sound is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    path = sound.storage_path
    ctx.db.delete(sound)
    audit(ctx.db, ctx, "sound.deleted", "sound_asset", sound_id)
    ctx.db.commit()
    if path and os.path.isfile(path):
        os.remove(path)
    return Response(status_code=204)


@router.get("/sounds/{sound_id}/file")
def sound_file(sound_id: uuid.UUID, ctx: TenantContext = CanView):
    sound = ctx.db.get(SoundAsset, sound_id)
    if sound is None or not os.path.isfile(sound.storage_path):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return FileResponse(
        sound.storage_path, media_type=sound.content_type, headers={"Cache-Control": "private"}
    )
