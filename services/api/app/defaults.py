"""Starter configuration copied into every new org. Admins can edit all of it.

These are *defaults for new tenants*, not business logic: nothing here is
assumed later in code, and each org edits its own copy in the dashboard.
"""

DEFAULT_PIPELINE = [
    # key, Arabic name, English name, is_won, is_lost
    ("new", "جديد", "New", False, False),
    ("contacted", "تم التواصل", "Contacted", False, False),
    ("qualified", "مؤهل", "Qualified", False, False),
    ("meeting", "موعد محجوز", "Meeting booked", False, False),
    ("won", "تم الإغلاق", "Won", True, False),
    ("lost", "خسارة", "Lost", False, True),
]

# Fallback order per capability; each org can reorder or disable these.
DEFAULT_PROVIDER_ORDER = {
    "realtime": ["gemini", "openai"],
    "llm": ["gemini", "groq", "openrouter", "openai"],
    "stt": ["groq", "azure", "openai"],
    "tts": ["silma", "cartesia", "elevenlabs", "fish", "minimax", "azure"],
    "embedding": ["gemini", "openai"],
}

# Starter wording for a new agent, in the org's language. Every line is editable in Agent Studio.
# Placeholders: {agent_name}, {business_name}, {contact_name}.
DEFAULT_AGENT_TEXT = {
    "ar": {
        "name": "سارة",
        "greeting": "السلام عليكم، معك {agent_name} من {business_name}.",
        "disclosure_line": "أنا مساعدة ذكية تعمل بالذكاء الاصطناعي.",
        "recording_line": "للعلم، قد تُسجَّل المكالمة لضمان الجودة.",
        "polite_close": "شكرًا جزيلًا على وقتك، يومك سعيد!",
    },
    "en": {
        "name": "Sara",
        "greeting": "Hello, this is {agent_name} from {business_name}.",
        "disclosure_line": "I'm an AI assistant.",
        "recording_line": "Just so you know, this call may be recorded for quality.",
        "polite_close": "Thank you so much for your time. Have a great day!",
    },
}
