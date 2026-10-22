FROM python:3.13-slim

# fastembed reads FASTEMBED_CACHE_PATH (fastembed/common/utils.py, define_cache_dir); the
# embedding model is downloaded there at build time so the container never fetches it at runtime.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=7860 \
    FASTEMBED_CACHE_PATH=/home/app/.cache/fastembed

# Hugging Face Spaces runs containers as uid 1000
RUN useradd --create-home --uid 1000 app
WORKDIR /home/app/backend

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY scripts ./scripts
COPY eval ./eval
COPY samples/manifest.json ./samples/manifest.json
RUN mkdir -p samples/downloads && chown -R app:app /home/app

USER app
RUN python -c "from app.embed import _model; _model()"

EXPOSE 7860
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
