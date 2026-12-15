FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY shopeasy ./shopeasy
COPY scripts ./scripts
COPY ui ./ui
COPY data ./data

# Pre-download the embedding model so containers start without network access to Hugging Face
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='/app/.cache/fastembed')"

EXPOSE 8000 8501
CMD ["uvicorn", "shopeasy.api:app", "--host", "0.0.0.0", "--port", "8000"]
