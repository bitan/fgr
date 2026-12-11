FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY tests ./tests
COPY pytest.ini .

# The recognition pipeline lives beside backend/ in the repo; the image mirrors
# that layout so app/paths.py resolves it without an install step.
COPY vision ./vision
ENV PYTHONPATH=/srv \
    FACEGATE_MODELS_DIR=/models

# Non-root, read-only friendly (control C29 in the security table).
RUN useradd --create-home --uid 10001 facegate
USER facegate

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s \
    CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/healthz')"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
