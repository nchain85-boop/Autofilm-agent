FROM python:3.12-slim

# ffmpeg for video, espeak-ng for offline voices, DejaVu fonts for titles/subtitles.
# Blender is optional: uncomment to render previs in Blender inside the container
# (adds ~1 GB). Without it the built-in white-model renderer is used.
RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg espeak-ng fonts-dejavu-core \
        # blender \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY autofilm ./autofilm
COPY web ./web

# Runs as a non-root user; runs are kept in /tmp (mount a volume there to keep them).
ENV AUTOFILM_RUNS_DIR=/tmp/autofilm-runs PORT=7860
RUN useradd -m -u 1000 user || true
USER 1000
EXPOSE 7860
CMD ["sh", "-c", "uvicorn autofilm.server:app --host 0.0.0.0 --port ${PORT}"]
