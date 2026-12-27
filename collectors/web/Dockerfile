# collector-web: Salesforce (read-only) and look-ups that need nobody's login.
FROM python:3.13-slim
RUN pip install --no-cache-dir "fastapi==0.115.6" "uvicorn[standard]==0.32.1" "httpx==0.28.1" "pydantic==2.10.4" \
        "trafilatura==2.0.0" "pypdf==5.1.0" "anthropic>=2.20"
WORKDIR /app
COPY common.py /app/common.py
COPY web/app.py web/database_update.py web/salesforce.py /app/web/
ENV PYTHONUNBUFFERED=1
EXPOSE 8000
USER nobody
CMD ["uvicorn", "web.app:app", "--host", "0.0.0.0", "--port", "8000", "--app-dir", "/app"]
