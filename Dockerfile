# Chỉ dùng thư viện chuẩn của Python: không pip install, không node_modules.
FROM python:3.13-alpine

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8

WORKDIR /app
COPY server.py ./
COPY static ./static

EXPOSE 8080
CMD ["python", "/app/server.py"]
