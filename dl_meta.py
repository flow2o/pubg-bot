"""Downloader uchun sof mantiq: linklar, sifatlar, caption, xatolarni tasniflash.

Tarmoq va Telegram chaqiruvi yo'q, shuning uchun to'liq test qilinadi.
"""
import re
from dataclasses import dataclass
from html import escape

# Faqat shu domenlar (SSRF himoyasi): host qat'iy, port va user@ qabul qilinmaydi.
_URL_RE = re.compile(
    r"(?<![\w.])(?P<url>https?://(?:"
    r"(?:(?:www|m)\.)?youtube\.com/(?:watch\?[^\s<>\"]*?v=[\w-]{6,}|shorts/[\w-]+|live/[\w-]+)"
    r"|youtu\.be/[\w-]+"
    r"|(?:(?:www|m)\.)?instagram\.com/(?:[\w.]+/)?(?:reels?|p|tv)/[\w-]+"
    r"|(?:(?:www|m)\.)?tiktok\.com/(?:@[\w.-]+/video/\d+|t/[\w-]+)"
    r"|(?:vm|vt)\.tiktok\.com/[\w-]+"
    r")(?:[/?&#][^\s<>\"]*)?)(?![^\s<>\".,)!?;])",
    re.IGNORECASE,
)

TIERS = (2160, 1440, 1080, 720, 480, 360, 240, 144)
MARK = "\u2063"  # i18n tarjimoni bu belgi bilan boshlangan matnga tegmaydi (asl caption buzilmasin)


def detect_url(text: str | None) -> str | None:
    """Matndan qo'llab-quvvatlanadigan birinchi linkni qaytaradi."""
    m = _URL_RE.search(text or "")
    return m.group("url").rstrip(".,)!?;") if m else None


def platform_name(url: str) -> str:
    host = re.sub(r"^https?://", "", url.lower()).split("/")[0]
    if host.endswith(("youtube.com", "youtu.be")):
        return "YouTube"
    if host.endswith("instagram.com"):
        return "Instagram"
    if host.endswith("tiktok.com"):
        return "TikTok"
    return "Video"


def normalize_url(url: str) -> str:
    """Cache/dedup kaliti: bir video turli ko'rinishdagi linklarda bir xil bo'lsin."""
    for pat, pre in (
        (r"(?:youtube\.com/watch\?(?:[^#]*?&)?v=|youtu\.be/|youtube\.com/(?:shorts|live)/)([\w-]+)", "yt:"),
        (r"instagram\.com/(?:[\w.]+/)?(?:reels?|p|tv)/([\w-]+)", "ig:"),
        (r"tiktok\.com/@[\w.-]+/video/(\d+)", "tt:"),
    ):
        m = re.search(pat, url)
        if m:
            return pre + m.group(1)
    return url.split("#")[0].split("?")[0].rstrip("/")


# ---------- sifatlar ----------
@dataclass(frozen=True)
class Quality:
    res: int            # 2160, 1080 ...; 0 = o'lcham noma'lum ("eng yaxshi")
    fmt: str            # yt-dlp format tanlovi
    size: int | None    # taxminiy hajm (bayt), noma'lum bo'lsa None

    @property
    def label(self) -> str:
        return {2160: "4K", 1440: "2K", 0: "Eng yaxshi"}.get(self.res, f"{self.res}p")


def resolution_of(width, height) -> int:
    """Vertikal va keng ekran videolar uchun to'g'ri «p» qiymati (1080x1920 ham, 1920x800 ham 1080p)."""
    if not height:
        return 0
    if not width:
        return _snap(int(height))
    return _snap(max(min(width, height), round(max(width, height) * 9 / 16)))


def _snap(v: int) -> int:
    for t in TIERS:
        if abs(v - t) <= t * 0.05:
            return t
    return v


def _size(f: dict, duration) -> int | None:
    s = f.get("filesize") or f.get("filesize_approx")
    if s:
        return int(s)
    if f.get("tbr") and duration:
        return int(f["tbr"] * 1000 / 8 * duration)
    return None


def _codec_rank(vcodec: str | None) -> int:
    v = (vcodec or "").lower()
    if v.startswith(("avc", "h264")):
        return 3          # Telegram ichida hamma qurilmada o'ynaydi
    if v.startswith(("hev", "hvc", "h265", "bytevc1")):
        return 2
    if v.startswith("vp"):
        return 1
    return 0


def parse_qualities(info: dict) -> list[Quality]:
    """Manba metadatasidagi HAQIQIY formatlardan sifatlar ro'yxati (eng yuqorisi birinchi)."""
    duration = info.get("duration")
    formats = [f for f in info.get("formats") or [] if f.get("format_id")]
    audios = [f for f in formats if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none")]
    audio = max(audios, key=lambda f: (f.get("language_preference") or 0, f.get("ext") == "m4a",
                                       f.get("abr") or f.get("tbr") or 0), default=None)
    best: dict[int, tuple] = {}
    for f in formats:
        if f.get("vcodec") == "none" or f.get("ext") == "mhtml":
            continue
        res = resolution_of(f.get("width"), f.get("height"))
        if not res:
            continue
        score = (f.get("fps") or 0, _codec_rank(f.get("vcodec")), f.get("tbr") or 0)
        if res not in best or score > best[res][0]:
            best[res] = (score, f)
    out = []
    for res in sorted(best, reverse=True):
        f = best[res][1]
        size = _size(f, duration)
        fmt = str(f["format_id"])
        if f.get("acodec") == "none" and audio:
            fmt += "+" + str(audio["format_id"])
            a = _size(audio, duration)
            size = size + a if size and a else size
        out.append(Quality(res, fmt, size))
    if not out:
        out.append(Quality(0, "bv*+ba/b", _size(info, duration)))
    return out


def pick_auto(qualities: list[Quality], cap: int) -> tuple[Quality | None, Quality | None]:
    """(tanlangan, o'tkazib yuborilgan_eng_yuqori). Hajmi noma'lum sifat sinab ko'riladi."""
    for q in qualities:
        if q.size is None or q.size <= cap:
            return q, (qualities[0] if q is not qualities[0] else None)
    return None, (qualities[0] if qualities else None)


# ---------- caption ----------
def _u16(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def truncate(s: str, limit: int) -> str:
    """Telegram limiti UTF-16 birliklarida o'lchanadi; emoji o'rtasidan kesilmaydi."""
    if _u16(s) <= limit:
        return s
    cut = s.encode("utf-16-le")[: max(limit - 1, 0) * 2].decode("utf-16-le", "ignore")
    return cut.rstrip() + "…"


def title_and_text(info: dict, url: str) -> tuple[str, str]:
    """Faqat platforma bergan matn. Instagram/TikTok «title»i yt-dlp tomonidan yasaladi, shuning uchun
    ularda post matni (description) ishlatiladi."""
    platform = platform_name(url)
    title = (info.get("title") or "").strip()
    text = (info.get("description") or "").strip()
    if platform == "YouTube":
        return title, text
    if platform == "Instagram":
        if re.fullmatch(r"(Video|Post|Reel) by .+", title):
            title = ""
        return ("" if text else title), text
    return "", text or title


def build_caption(title: str, text: str, limit: int = 1024) -> tuple[str, bool]:
    """(HTML caption, qisqartirildimi)."""
    title = title.strip()
    text = text.strip()
    t = truncate(title, 250)
    room = limit - 1 - (_u16(t) + 2 if t else 0)
    body = truncate(text, room)
    parts = []
    if t:
        parts.append(f"<b>{escape(t, quote=False)}</b>")
    if body:
        parts.append(escape(body, quote=False))
    cap = "\n\n".join(parts)
    return (MARK + cap if cap else ""), (body != text or t != title)


def split_text(text: str, size: int = 3500) -> list[str]:
    out = []
    while text:
        part = text[:size]
        if len(text) > size and "\n" in part[size // 2:]:
            part = part[: part.rindex("\n") + 1]
        out.append(part)
        text = text[len(part):]
    return out


# ---------- xatolar ----------
ERRORS: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("ffmpeg", ("ffmpeg", "ffprobe"), "Serverda ffmpeg ishlamayapti. Administratorga xabar bering."),
    ("disk", ("no space left", "errno 28", "disk quota"), "Serverda joy tugagan. Keyinroq urinib ko'ring."),
    ("rate", ("429", "too many requests", "rate-limit", "rate limit"),
     "Platforma vaqtincha cheklov qo'ydi. Birozdan keyin qayta urining."),
    ("private", ("private video", "is private", "private account"), "Bu video yopiq (private). Faqat ochiq linklar yuklanadi."),
    ("login", ("login required", "sign in", "log in", "cookies", "not a bot", "empty media response"),
     "Platforma bu video uchun akkauntga kirishni talab qilyapti."),
    ("deleted", ("has been removed", "been deleted", "404", "does not exist", "account has been terminated"),
     "Video o'chirilgan yoki topilmadi."),
    ("forbidden", ("403", "forbidden"), "Platforma so'rovni rad etdi (403). Keyinroq urinib ko'ring."),
    ("format", ("requested format", "no video formats"), "Tanlangan sifat hozir mavjud emas. Linkni qayta yuboring."),
    ("unavailable", ("video unavailable", "not available", "unavailable in your", "geo"),
     "Video mavjud emas yoki server joylashgan hududda ochilmaydi."),
    ("unsupported", ("unsupported url", "no suitable extractor", "no video"),
     "Bu linkda qo'llab-quvvatlanadigan video yo'q."),
    ("timeout", ("timed out", "timeout"), "Tarmoq javob bermadi (timeout). Qayta urinib ko'ring."),
    ("interrupted", ("incomplete", "connection reset", "connection aborted", "broken pipe", "getaddrinfo",
                     "temporary failure", "remote end closed", "http error 5", "did not get any data"),
     "Yuklash uzilib qoldi. Qayta urinib ko'ring."),
)
TRANSIENT = {"timeout", "interrupted"}


def classify(exc: Exception) -> tuple[str, str]:
    msg = str(exc).lower()
    # URL/ID ichidagi raqamlar xato kodi deb o'qilmasin
    msg = re.sub(r"https?://\S+", "", msg)
    msg = re.sub(r"\[[\w:.]+\] [\w-]+:", "", msg)
    for code, needles, text in ERRORS:
        for n in needles:
            if re.search(rf"\b{n}\b" if n.isdigit() or n == "geo" else re.escape(n), msg):
                return code, text
    return "unknown", "Yuklab bo'lmadi. Link ochiq ekanini tekshirib, qayta urinib ko'ring."


def redact(s: str) -> str:
    """Log uchun: token, sessiya va URL query qismini yashiradi."""
    s = re.sub(r"\d{6,}:[\w-]{30,}", "<token>", s)
    s = re.sub(r"(https?://[^\s?]+)\?\S+", r"\1?…", s)
    return s[:600]
