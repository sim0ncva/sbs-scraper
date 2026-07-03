FROM mcr.microsoft.com/playwright/python:v1.49.0-jammy

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py .

# Logs sin buffer para que Render los muestre en tiempo real
ENV PYTHONUNBUFFERED=1

# Render inyecta $PORT; el shell del CMD lo expande al arrancar
CMD uvicorn main:app --host 0.0.0.0 --port ${PORT:-10000} --workers 1
