"""Loglardagi maxfiy ma'lumotlarni yashirish (token, API kalit, telefon, sessiya)."""
import logging
import re
import traceback

_PATTERNS = (
    (re.compile(r"(?<!\d)\d{6,}:[A-Za-z0-9_-]{30,}"), "<bot-token>"),
    (re.compile(r"AIza[0-9A-Za-z_-]{30,}|sk-[A-Za-z0-9_-]{20,}"), "<api-key>"),
    (re.compile(r"gAAAA[A-Za-z0-9_=-]{30,}"), "<encrypted>"),
    (re.compile(r"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/=_-]{200,}"), "<session>"),
    (re.compile(r"(?<![\w+])\+\d{9,15}(?!\d)"), "<phone>"),
    (re.compile(r"(?i)\b(api[_-]?key|api_hash|password|secret|session_key|token)(\s*[=:]\s*)([^\s&'\",}]+)"), r"\1\2<hidden>"),
)


def redact(text) -> str:
    s = str(text)
    for pat, repl in _PATTERNS:
        s = pat.sub(repl, s)
    return s


def install() -> None:
    """Barcha logger'lar uchun bir marta: xabar va traceback yozilishidan oldin tozalanadi."""
    old = logging.getLogRecordFactory()
    if getattr(old, "_logsafe", False):
        return

    def factory(*args, **kwargs):
        record = old(*args, **kwargs)
        try:
            record.msg, record.args = redact(record.getMessage()), ()
            if record.exc_info and record.exc_info[0]:
                record.exc_text = redact("".join(traceback.format_exception(*record.exc_info)).rstrip())
        except Exception:  # log yozish hech qachon botni yiqitmasin
            pass
        return record

    factory._logsafe = True
    logging.setLogRecordFactory(factory)
