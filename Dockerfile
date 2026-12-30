FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends git postgresql-client ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./requirements.txt
COPY requirements-semantic.txt ./requirements-semantic.txt
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && python -m pip install --no-cache-dir -r requirements-semantic.txt

COPY config ./config
COPY database ./database
COPY frontend ./frontend
COPY src ./src
COPY railway_start.py ./railway_start.py

CMD ["python", "-B", "railway_start.py"]
