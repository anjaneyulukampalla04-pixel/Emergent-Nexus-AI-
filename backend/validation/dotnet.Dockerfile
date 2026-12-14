FROM mcr.microsoft.com/dotnet/sdk:10.0

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /queue/pending/dotnet /queue/running/dotnet /queue/results \
    && chmod 700 /queue /queue/pending /queue/running /queue/pending/dotnet /queue/running/dotnet /queue/results

WORKDIR /runner
COPY app/validation/dotnet_worker.py /runner/dotnet_worker.py
ENV VALIDATION_QUEUE_DIR=/queue
CMD ["python3", "/runner/dotnet_worker.py"]
