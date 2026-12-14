FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /runner
COPY validation/requirements.txt /runner/requirements.txt
RUN pip install --no-cache-dir -r /runner/requirements.txt \
    && mkdir -p /queue/pending /queue/running /queue/results \
    && chmod 700 /queue /queue/pending /queue/running /queue/results
COPY app/validation/worker.py /runner/worker.py
CMD ["python", "/runner/worker.py"]
