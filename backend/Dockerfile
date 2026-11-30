FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PROJECT_ROOT=/app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home appuser
COPY backend/app /app/app
COPY database /app/database
COPY data/processed /app/data/processed
COPY frontend/public/model.json /app/frontend/public/model.json
COPY README.md DATA_PROVENANCE.md /app/
COPY knowledge /app/knowledge
COPY scripts /app/scripts
COPY evaluation /app/evaluation
COPY processing /app/processing
COPY tests /app/tests
COPY requirements-test.txt /app/requirements-test.txt
RUN mkdir -p /app/evidence/sprint3 && chown -R appuser:appuser /app/evidence
USER appuser
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
