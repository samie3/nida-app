"""Print a stable Fernet key derived from SECRET_KEY (used when ENCRYPTION_KEY is not set on Render)."""
import base64
import hashlib
import os

secret = os.getenv("SECRET_KEY", "")
if len(secret) < 32:
    raise SystemExit("SECRET_KEY missing or too short")
print(base64.urlsafe_b64encode(hashlib.sha256(("nida-enc:" + secret).encode()).digest()).decode())
