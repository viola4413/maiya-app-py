FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
ENV PORT=8080 PYTHONUNBUFFERED=1
EXPOSE 8080
RUN useradd -m appuser
USER appuser
CMD ["sh", "-c", "uvicorn app.main:create_default_app --factory --host 0.0.0.0 --port ${PORT:-8080}"]
