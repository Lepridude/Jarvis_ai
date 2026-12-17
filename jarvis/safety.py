"""OpenUltron secret detector adapted for Russian local notes in Jarvis AI."""

import os
import re

HIDDEN = "[hidden]"

_PATTERNS = [
    re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|$)",
        re.DOTALL,
    ),
    re.compile(
        r"\b(?:sk|rk|pk)-[A-Za-z0-9_-]{16,}"
    ),  # OpenAI / OpenRouter / Stripe style
    re.compile(r"\bnvapi-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\brm-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|github_pat)_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    re.compile(r"\bxox[abpr]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\b\d{8,10}:AA[A-Za-z0-9_-]{30,}"),  # Telegram bot token
    re.compile(
        r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
    ),  # JWT
]
# "password: hunter2", "PIN is 4821", "api key = abc..."
_LABELLED = re.compile(
    r"(?i)\b(пароль|код доступа|секрет|токен|пин|ключ|password|passcode|passwd|pwd|pin|cvv|cvc|secret|api[ _-]?key|access[ _-]?token|auth[ _-]?token)"
    r"(\s*(?:is|это|:|=|-| )\s*)(\S+)"
)
# "Your OTP is 482913", "verification code: 5521"
_OTP = re.compile(
    r"(?i)\b(otp|one[- ]time|verification|security|login|sign[- ]?in|auth\w*|confirmation)\b"
    r"([^.\n\d]{0,40}?)\b(\d{4,8})\b"
)
_CARD = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total, alt = total + d, not alt
    return total % 10 == 0


def _env_secrets() -> list[str]:
    words = (
        "KEY",
        "TOKEN",
        "PASSWORD",
        "SECRET",
        "_ICS",
    )  # _ICS: the private calendar address
    return sorted(
        {
            v
            for k, v in os.environ.items()
            if any(w in k.upper() for w in words) and len(v.strip()) >= 8
        },
        key=len,
        reverse=True,
    )


def redact(text: str) -> str:
    if not text:
        return text
    for value in _env_secrets():
        text = text.replace(value, HIDDEN)
    for pat in _PATTERNS:
        text = pat.sub(HIDDEN, text)
    text = _LABELLED.sub(lambda m: f"{m.group(1)}{m.group(2)}{HIDDEN}", text)
    text = _OTP.sub(lambda m: f"{m.group(1)}{m.group(2)}{HIDDEN}", text)

    def card(m: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", m.group(0))
        return HIDDEN if 13 <= len(digits) <= 19 and _luhn(digits) else m.group(0)

    return _CARD.sub(card, text)


def looks_secret(text: str) -> bool:
    return redact(text) != text
