"""dl_ui oqimi: soxta bot va soxta userbot bilan (Telegram va platforma chaqirilmaydi)."""
import asyncio
import os
from types import SimpleNamespace as NS

import dl
import dl_ui
from test_dl import INFO, patch, reset, writer


class Msg:
    def __init__(self):
        self.edits, self.deleted = [], False

    async def edit_text(self, text, **k):
        self.edits.append(text)

    async def delete(self):
        self.deleted = True


class Bot:
    def __init__(self):
        self.calls, self.status = [], Msg()

    async def send_message(self, chat, text, **k):
        self.calls.append(("msg", text))
        return self.status

    async def send_video(self, chat, video, **k):
        self.calls.append(("video", video, k))
        return NS(video=NS(file_id="FID"))

    async def send_audio(self, chat, audio, **k):
        self.calls.append(("audio", audio, k))
        return NS(audio=NS(file_id="AID"))

    async def copy_message(self, **k):
        self.calls.append(("copy", k))


class Client:
    def __init__(self):
        self.sent, self.deleted = [], []

    async def send_file(self, chat, path, **k):
        assert os.path.exists(path)
        self.sent.append(k)
        return NS(id=77)

    async def delete_messages(self, chat, ids):
        self.deleted += ids


def fresh():
    reset()
    dl_ui.sent_cache._d.clear()
    dl_ui.rate._d.clear()
    dl.sweep_tmp()


async def run(bot, want=None, url="https://youtu.be/abc", uid=5):
    await dl_ui._start_video(bot, uid, 1, 10, url, want)


async def test_small_video_then_cached_file_id():
    fresh()
    bot, calls = Bot(), []
    with patch(dl, _run_ydl=writer(500, calls=calls), MIN_GAP=0, MIN_FREE_MB=0):
        await run(bot)
        await run(bot)
    videos = [c for c in bot.calls if c[0] == "video"]
    assert len(videos) == 2 and videos[1][1] == "FID"
    assert [c[1] for c in calls].count(True) == 1
    assert bot.status.deleted and dl.sweep_tmp() == 0 and not dl_ui._jobs and not dl_ui.queue.running


async def test_big_video_goes_through_userbot_and_store_is_cleaned():
    fresh()
    bot, client = Bot(), Client()

    async def get_client():
        return client

    with patch(dl, _run_ydl=writer(3000), MIN_GAP=0, MIN_FREE_MB=0, MAX_BYTES=1000), \
            patch(dl_ui, _userbot_client=get_client, STORE_CHAT_ID=-100):
        await run(bot)
    assert client.sent[0]["parse_mode"] == "html" and client.deleted == [77]
    assert any(c[0] == "copy" for c in bot.calls) and dl.sweep_tmp() == 0


async def test_without_userbot_auto_falls_back_with_notice_and_button_refuses():
    fresh()
    bot = Bot()
    with patch(dl, _run_ydl=writer(500), MIN_GAP=0, MIN_FREE_MB=0, MAX_BYTES=60_000):
        await run(bot)
        assert "4K" in bot.status.edits[-1] and "1080p" in bot.status.edits[-1]
        await run(bot, want=2160)
    assert bot.status.edits[-1].startswith("❌") and len([c for c in bot.calls if c[0] == "video"]) == 1


async def test_platform_error_is_shown():
    fresh()
    bot = Bot()

    def private(url, opts, download=True):
        raise RuntimeError("Private video")

    with patch(dl, _run_ydl=private, MIN_GAP=0):
        await run(bot)
    assert "private" in bot.status.edits[-1] and not dl_ui.queue.running


async def test_audio_extract():
    fresh()
    bot = Bot()

    async def work(status, p, kb):
        return await dl_ui._send_audio(bot, 1, 10, "https://youtu.be/abc", p)

    with patch(dl, _run_ydl=writer(100), MIN_GAP=0):
        await dl_ui._run_job(5, 1, 10, bot, "Audio", work)
    assert bot.calls[-1][0] == "audio" and dl.sweep_tmp() == 0


async def test_cancel_stops_download():
    fresh()
    bot = Bot()

    def slow(url, opts, download=True):
        if not download:
            return dict(INFO)
        for _, p, _t in list(dl_ui._jobs.values()):
            p.cancel()
        opts["progress_hooks"][0]({"status": "downloading", "downloaded_bytes": 1})

    with patch(dl, _run_ydl=slow, MIN_GAP=0, MIN_FREE_MB=0):
        await run(bot)
    assert "Bekor" in bot.status.edits[-1] and dl.sweep_tmp() == 0


def test_status_text():
    p = dl.Progress()
    p.ydl_hook({"status": "downloading", "downloaded_bytes": 45, "total_bytes": 100, "speed": 2_097_152})
    text = dl_ui._status_text(p, "Video")
    assert "45%" in text and "2.0 MB/s" in text
