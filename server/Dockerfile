FROM python:3.12-slim

WORKDIR /app
RUN pip install --no-cache-dir -i https://mirrors.cloud.tencent.com/pypi/simple --trusted-host mirrors.cloud.tencent.com pymysql==1.1.1 cryptography

COPY server.py /app/server.py
COPY ai_arena.py /app/ai_arena.py
COPY db_adapter.py /app/db_adapter.py
COPY web /app/web
COPY uploads /app/uploads

RUN mkdir -p /data/uploads
ENV PORT=8787 \
    DB_PATH=/data/fishbrain.db \
    UPLOAD_DIR=/data/uploads \
    PYTHONUNBUFFERED=1

EXPOSE 8787
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/health')" || exit 1

CMD ["python", "server.py"]
