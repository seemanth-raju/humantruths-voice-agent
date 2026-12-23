FROM python:3.11-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DATABASE_PATH=/app/data/interviews.sqlite3
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir --default-timeout=60 --retries 5 -r requirements.txt
# Speaker-isolation model (74 MB): fetched now so the first call does not wait for it.
RUN python -m voxlock download
COPY app ./app
COPY simulations ./simulations
COPY bot.py .
COPY web ./web
RUN mkdir -p data
EXPOSE 7860
CMD ["python", "-m", "uvicorn", "app.server:app", "--host", "0.0.0.0", "--port", "7860"]
