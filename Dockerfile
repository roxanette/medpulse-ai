FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8080
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY static ./static
RUN useradd -r -u 10001 appuser && chown -R appuser /srv
USER appuser
EXPOSE 8080
HEALTHCHECK CMD python -c "import urllib.request,os;urllib.request.urlopen(f'http://localhost:{os.environ[\"PORT\"]}/healthz')"
# Cloud Run injects $PORT. Single instance keeps the demo's in-memory approval state consistent.
CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --no-server-header
