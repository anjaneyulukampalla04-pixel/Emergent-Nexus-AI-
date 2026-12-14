FROM eclipse-temurin:25-jdk

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /queue/pending/java /queue/running/java /queue/results \
    && chmod 700 /queue /queue/pending /queue/running /queue/pending/java /queue/running/java /queue/results

WORKDIR /runner
COPY app/validation/java_worker.py /runner/java_worker.py
ENV VALIDATION_QUEUE_DIR=/queue
CMD ["python3", "/runner/java_worker.py"]
