FROM node:20-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /opt/aether-node-toolchain/node_modules /queue/pending/node /queue/running/node /queue/results \
    && chmod 700 /queue /queue/pending /queue/running /queue/pending/node /queue/running/node /queue/results

WORKDIR /runner
COPY app/validation/node_worker.py /runner/node_worker.py
ENV VALIDATION_QUEUE_DIR=/queue
CMD ["python3", "/runner/node_worker.py"]
