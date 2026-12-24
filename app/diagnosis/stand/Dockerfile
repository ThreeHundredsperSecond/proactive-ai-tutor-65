FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir fastapi==0.168.4 uvicorn==0.58.0 httpx==0.29.0 pydantic==2.14.4 pydantic-settings==2.16.4
COPY app app
USER 10001:10001
CMD ["python", "-m", "uvicorn", "app.diagnosis.stand.preview:app", "--host", "127.0.0.1", "--port", "8000"]
