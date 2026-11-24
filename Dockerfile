FROM python:3.13-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 STUDIO_PORT=8765
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core espeak-ng && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY studio studio
COPY web web
CMD ["sh", "-c", "exec uvicorn studio.main:app --host 0.0.0.0 --port $STUDIO_PORT --no-access-log"]
