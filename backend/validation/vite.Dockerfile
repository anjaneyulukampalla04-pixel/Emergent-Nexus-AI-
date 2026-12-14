FROM node:20-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 \
    && rm -rf /var/lib/apt/lists/*

RUN npm install --prefix /opt/aether-node-toolchain --ignore-scripts --no-audit --no-fund --save-exact \
    vite@5.4.14 typescript@5.6.3 @vitejs/plugin-react@4.3.4 \
    react@18.2.0 react-dom@18.2.0 @types/react@18.3.12 @types/react-dom@18.3.1 \
    react-router-dom@6.20.0 axios@1.7.9 zustand@4.4.7 lucide-react@0.294.0 \
    tailwindcss@3.4.16 postcss@8.4.49 autoprefixer@10.4.20

WORKDIR /runner
RUN mkdir -p /queue/pending/vite /queue/running/vite /queue/results \
    && chmod 700 /queue /queue/pending /queue/running /queue/pending/vite /queue/running/vite /queue/results
COPY app/validation/vite_worker.py /runner/vite_worker.py
CMD ["python3", "/runner/vite_worker.py"]
