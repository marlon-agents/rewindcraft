FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir pillow

WORKDIR /app
COPY wrapped.py index.html ./

ENV HOST=0.0.0.0
EXPOSE 8000

CMD ["python3", "wrapped.py"]
