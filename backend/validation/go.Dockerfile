FROM golang:1.27.5-alpine3.25

RUN apk add --no-cache python3 \
    && mkdir -p /queue/pending/go /queue/running/go /queue/results /work \
    && chmod 700 /queue /queue/pending /queue/running /queue/pending/go /queue/running/go /queue/results /work

WORKDIR /runner
COPY app/validation/go_worker.py /runner/go_worker.py
ENV VALIDATION_QUEUE_DIR=/queue
ENV VALIDATION_WORK_DIR=/work
CMD ["python3", "/runner/go_worker.py"]
