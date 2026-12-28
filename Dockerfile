FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY api.py catalog.py engine.py index.html ./
USER 65534
CMD ["sh","-c","exec uvicorn api:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --no-access-log"]
