"""Video va musiqa yuklash: YouTube, Instagram, TikTok linklari.

- Faqat ochiq (public) linklar.
- Video: 720p gacha, Telegram bot yuboradigan hajm chegarasidan (DL_MAX_MB, standart 50 MB) oshmasa.
  Katta bo'lsa 480p ga tushadi.
- Musiqa: videodagi audio MP3 ga aylantiriladi (ffmpeg kerak).
- Fayllar yuborilgandan keyin darhol o'chiriladi, hech narsa saqlanmaydi.
- Yuklash bloklovchi (sync) bo'lgani uchun UI qatlami uni asyncio.to_thread orqali chaqiradi.
"""
import glob
import logging
import os
import re
import secrets
import shutil
import tempfile
import time

log = logging.getLogger("dl")

ENABLED = os.getenv("DL_ENABLED", "1") != "0"
# Telegram bot API orqali yuboriladigan fayl chegarasi (standart 50 MB).
MAX_MB = int(os.getenv("DL_MAX_MB", "50") or 50)
MAX_BYTES = MAX_MB * 1024 * 1024
KEY_TTL = 24 * 3600

VIDEO_FORMATS = (
    "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720][ext=mp4]/b[height<=720]",
    "bv*[height<=480]+ba/b[height<=480]",
)

_URL_RE = re.compile(
    r"(?P<url>https?://(?:www\.|m\.)?(?:"
    r"youtube\.com/(?:watch\?[^\s]*?v=[\w-]{6,}|shorts/[\w-]+|live/[\w-]+)"
    r"|youtu\.be/[\w-]+"
    r"|instagram\.com/(?:reels?|p|tv)/[\w-]+"
    r"|tiktok\.com/@[\w.-]+/video/\d+"
    r"|(?:vm|vt)\.tiktok\.com/[\w-]+"
    r")[^\s]*)",
    re.IGNORECASE,
)


class DlError(Exception):
    """Foydalanuvchiga ko'rsatiladigan, tushunarli xato."""


class TooBig(DlError):
    pass


def detect_url(text: str | None) -> str | None:
    """Matndan qo'llab-quvvatlanadigan birinchi linkni qaytaradi."""
    if not text:
        return None
    m = _URL_RE.search(text)
    if not m:
        return None
    return m.group("url").rstrip(".,)!?;")


def platform_name(url: str) -> str:
    u = url.lower()
    if "youtu" in u:
        return "YouTube"
    if "instagram" in u:
        return "Instagram"
    if "tiktok" in u:
        return "TikTok"
    return "Video"


# --- qisqa kalitlar: "🎵 Musiqani yuklash" tugmasi callback_data ga URL sig'maydi ---
_KEYS: dict[str, tuple[str, float]] = {}


def _prune() -> None:
    now = time.time()
    for k in [k for k, (_, t) in _KEYS.items() if now - t > KEY_TTL]:
        _KEYS.pop(k, None)


def remember(url: str) -> str:
    _prune()
    key = secrets.token_urlsafe(8)
    _KEYS[key] = (url, time.time())
    return key


def recall(key: str) -> str | None:
    item = _KEYS.get(key)
    if not item:
        return None
    url, ts = item
    if time.time() - ts > KEY_TTL:
        _KEYS.pop(key, None)
        return None
    return url


# --- yuklash ---
def _ydl_opts(out_dir: str, fmt: str, audio: bool = False) -> dict:
    opts = {
        "outtmpl": os.path.join(out_dir, "%(id)s.%(ext)s"),
        "format": fmt,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 30,
        "retries": 2,
        "merge_output_format": "mp4",
    }
    if audio:
        opts["postprocessors"] = [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}
        ]
    return opts


def _run_ydl(url: str, opts: dict) -> dict:
    """yt-dlp ni chaqiradi (testlarda shu funksiya almashtiriladi)."""
    import yt_dlp  # lazy: testlar va boshqa modullar yt-dlp siz ham ishlashi uchun

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    return info or {}


def _find(tmp: str, exts: tuple[str, ...]) -> str | None:
    for ext in exts:
        found = sorted(glob.glob(os.path.join(tmp, f"*{ext}")))
        if found:
            return found[0]
    return None


def _friendly(exc: Exception) -> str:
    msg = str(exc).lower()
    if "ffmpeg" in msg or "ffprobe" in msg:
        return "Serverda ffmpeg o'rnatilmagan, musiqa ajratib bo'lmadi."
    if "private" in msg or "login" in msg or "sign in" in msg or "cookies" in msg:
        return "Bu video yopiq yoki platforma yuklashga ruxsat bermadi. Ochiq linkni yuboring."
    if "unsupported url" in msg or "no video" in msg:
        return "Bu link qo'llab-quvvatlanmaydi."
    return "Yuklab bo'lmadi. Link ochiq ekanini va platforma cheklamaganini tekshiring."


def cleanup(tmp: str | None) -> None:
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)


def download_video(url: str) -> tuple[str, str, str]:
    """Videoni yuklaydi. Qaytaradi: (fayl_yo'li, sarlavha, vaqtinchalik_papka).

    Chaqiruvchi cleanup(tmp) ni albatta chaqirishi kerak.
    """
    tmp = tempfile.mkdtemp(prefix="dl_")
    try:
        title = ""
        for fmt in VIDEO_FORMATS:
            try:
                info = _run_ydl(url, _ydl_opts(tmp, fmt))
            except Exception as e:  # yt-dlp xatolarini tushunarli qilib qaytaramiz
                log.warning("video yuklash xatosi: %s", e)
                raise DlError(_friendly(e)) from e
            title = (info.get("title") or title or "").strip()
            path = _find(tmp, (".mp4", ".webm", ".mkv", ".mov"))
            if not path:
                continue
            if os.path.getsize(path) <= MAX_BYTES:
                return path, title, tmp
            log.info("fayl %s MB, chegaradan katta, pastroq sifatga o'tiladi", os.path.getsize(path) // 1048576)
            os.remove(path)
        raise TooBig(f"Video {MAX_MB} MB dan katta, Telegram orqali yuborib bo'lmaydi.")
    except DlError:
        cleanup(tmp)
        raise
    except Exception as e:
        cleanup(tmp)
        log.exception("video yuklashda kutilmagan xato")
        raise DlError(_friendly(e)) from e


def download_audio(url: str) -> tuple[str, str, str]:
    """Videodagi musiqani MP3 qilib yuklaydi. Qaytaradi: (fayl_yo'li, sarlavha, vaqtinchalik_papka)."""
    tmp = tempfile.mkdtemp(prefix="dla_")
    try:
        try:
            info = _run_ydl(url, _ydl_opts(tmp, "bestaudio/best", audio=True))
        except Exception as e:
            log.warning("musiqa yuklash xatosi: %s", e)
            raise DlError(_friendly(e)) from e
        path = _find(tmp, (".mp3", ".m4a", ".opus", ".webm"))
        if not path:
            raise DlError("Musiqani ajratib bo'lmadi.")
        if os.path.getsize(path) > MAX_BYTES:
            raise TooBig(f"Musiqa fayli {MAX_MB} MB dan katta.")
        title = (info.get("title") or "").strip()
        return path, title, tmp
    except DlError:
        cleanup(tmp)
        raise
    except Exception as e:
        cleanup(tmp)
        log.exception("musiqa yuklashda kutilmagan xato")
        raise DlError(_friendly(e)) from e
