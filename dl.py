"""Video va musiqa yuklash: YouTube, Instagram, TikTok linklari.

- Faqat ochiq (public) linklar.
- Video: 720p gacha. Oddiy bot 50 MB gacha yuboradi (DL_MAX_MB).
  Katta fayl (DL_BIG_MAX_MB, standart 2000 MB) admin akkaunti orqali yuklanadi, keyin bot nusxalaydi.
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
# Bot API orqali yuboriladigan fayl chegarasi (standart 50 MB).
MAX_MB = int(os.getenv("DL_MAX_MB", "50") or 50)
MAX_BYTES = MAX_MB * 1024 * 1024
# Akkaunt (MTProto) orqali yuboriladigan katta fayl chegarasi (2 GB, Premium bo'lsa 4 GB).
BIG_MAX_MB = int(os.getenv("DL_BIG_MAX_MB", "2000") or 2000)
BIG_MAX_BYTES = BIG_MAX_MB * 1024 * 1024
KEY_TTL = 24 * 3600

VIDEO_FORMATS = (
    "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720][ext=mp4]/b[height<=720]",
    "bv*[height<=480]+ba/b[height<=480]",
    # Instagram kabi saytlarda balandlik ma'lum bo'lmaydi: oxirgi chora, mavjud eng yaxshi format
    "b/best",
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


class Progress:
    """Yuklash holati. Yuklovchi oqimi yozadi, UI qatlami o'qiydi (jonli foiz uchun)."""

    def __init__(self) -> None:
        self.stage = "start"  # start | download | merge | upload | done
        self.pct = 0.0
        self.speed = 0.0  # bayt/soniya

    def ydl_hook(self, d: dict) -> None:
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            self.stage = "download"
            self.pct = (done * 100.0 / total) if total else 0.0
            self.speed = float(d.get("speed") or 0.0)
        elif status == "finished":
            self.stage = "merge"

    def upload_cb(self, sent: int, total: int) -> None:
        self.stage = "upload"
        self.pct = (sent * 100.0 / total) if total else 0.0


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
def _ydl_opts(out_dir: str, fmt: str, audio: bool = False, progress: Progress | None = None) -> dict:
    opts = {
        "outtmpl": os.path.join(out_dir, "%(id)s.%(ext)s"),
        "format": fmt,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 30,
        "retries": 2,
        "concurrent_fragment_downloads": 4,  # HLS/DASH bo'laklarini parallel yuklash (tezroq)
        "merge_output_format": "mp4",
    }
    if progress is not None:
        opts["progress_hooks"] = [progress.ydl_hook]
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


def download_video(url: str, progress: Progress | None = None,
                   limit: int | None = None) -> tuple[str, str, str]:
    """Videoni yuklaydi. Qaytaradi: (fayl_yo'li, sarlavha, vaqtinchalik_papka).

    limit: fayl hajmi chegarasi (bayt). Standart — MAX_BYTES (bot API).
    Chaqiruvchi cleanup(tmp) ni albatta chaqirishi kerak.
    """
    cap = MAX_BYTES if limit is None else limit
    tmp = tempfile.mkdtemp(prefix="dl_")
    try:
        title = ""
        last_exc = None
        for fmt in VIDEO_FORMATS:
            try:
                info = _run_ydl(url, _ydl_opts(tmp, fmt, progress=progress))
            except Exception as e:  # format topilmasa keyingi variantni sinaymiz
                log.warning("video yuklash xatosi (format %s): %s", fmt, e)
                last_exc = e
                continue
            title = (info.get("title") or title or "").strip()
            path = _find(tmp, (".mp4", ".webm", ".mkv", ".mov"))
            if not path:
                continue
            if os.path.getsize(path) <= cap:
                return path, title, tmp
            log.info("fayl %s MB, chegaradan katta, pastroq sifatga o'tiladi", os.path.getsize(path) // 1048576)
            os.remove(path)
        if last_exc is not None:
            raise DlError(_friendly(last_exc)) from last_exc
        raise TooBig(f"Video {cap // 1048576} MB dan katta.")
    except DlError:
        cleanup(tmp)
        raise
    except Exception as e:
        cleanup(tmp)
        log.exception("video yuklashda kutilmagan xato")
        raise DlError(_friendly(e)) from e


def download_audio(url: str, progress: Progress | None = None) -> tuple[str, str, str]:
    """Videodagi musiqani MP3 qilib yuklaydi. Qaytaradi: (fayl_yo'li, sarlavha, vaqtinchalik_papka)."""
    tmp = tempfile.mkdtemp(prefix="dla_")
    try:
        try:
            info = _run_ydl(url, _ydl_opts(tmp, "bestaudio/best", audio=True, progress=progress))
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
