FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-rus \
       tesseract-ocr-fra tesseract-ocr-chi-sim fonts-dejavu-core fonts-noto-cjk ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir "yt-dlp[default,deno,curl-cffi]>=2026.7.4"  # YouTube JS va TikTok uchun
COPY . .

# bot.db va .session_key shu papkada saqlanadi (Render'da doimiy disk ulanadi)
ENV DATA_DIR=/data \
    PYTHONUNBUFFERED=1 \
    OMP_THREAD_LIMIT=1
CMD ["python", "bot.py"]
