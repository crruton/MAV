# MAV как веб-сервис: движок отдаёт API и интерфейс на порту 3900.
FROM python:3.12-slim

# ffmpeg нужен для экспорта MP3.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY engine/pyproject.toml engine/pyproject.toml
COPY engine/mav_engine engine/mav_engine

# Пусто — только каркас с бэкендом stub. "kokoro,accent" — русский синтез.
ARG MAV_EXTRAS=""
RUN pip install --no-cache-dir \
      --extra-index-url https://download.pytorch.org/whl/cpu \
      "./engine${MAV_EXTRAS:+[$MAV_EXTRAS]}"

COPY renderer /app/web

RUN useradd --create-home mav && mkdir /data && chown mav:mav /data
USER mav

ENV MAV_HOST=0.0.0.0 \
    MAV_PORT=3900 \
    MAV_DATA_DIR=/data \
    MAV_WEB_DIR=/app/web \
    PYTHONUNBUFFERED=1

VOLUME /data
EXPOSE 3900

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:3900/health', timeout=3)"

CMD ["python", "-m", "mav_engine"]
