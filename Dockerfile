FROM python:3.11-slim

# System packages needed to build psycopg2
RUN apt-get update && apt-get install -y gcc libpq-dev && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000
ENV PYTHONUNBUFFERED=1

# Secrets are passed at run time, never baked into the image:
#   docker run --env-file .env -p 8000:8000 project-portal
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
