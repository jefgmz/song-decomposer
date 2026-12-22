# syntax=docker/dockerfile:1.7
# Song Decomposer: web app + analysis in one container.
#   docker compose up --build     → http://localhost:8000
# Build without Demucs (image ~1 GB smaller, DSP separation): --build-arg WITH_DEMUCS=0

# ---------- UI (React + Vite) ----------
FROM node:22-alpine@sha256:83d923b3c7447fd998cbada9d918d67f64efc7375a104f4ce681f0e8cd496400 AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# ---------- App (Python) ----------
FROM python:3.11-slim@sha256:d53230baf257e695b3d3096b8bfe47bb24ebde171eb74b9d3c5164cf017849cf AS app
ARG WITH_DEMUCS=1
ARG WITH_FFMPEG=1
ENV PYTHONUNBUFFERED=1 \
    UV_NO_CACHE=1 \
    DECOMPOSER_DATA=/data \
    DECOMPOSER_WEB=/app/web \
    XDG_CACHE_HOME=/cache \
    TORCH_HOME=/opt/models/torch \
    NUMBA_CACHE_DIR=/cache/numba \
    DECOMPOSER_CACHE=/cache/song-decomposer
# ffmpeg: only for m4a/aac (WAV, AIFF, FLAC and MP3 are read without it).
RUN if [ "$WITH_FFMPEG" = "1" ]; then \
      apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*; \
    fi
COPY --from=ghcr.io/astral-sh/uv:0.9@sha256:538e0b39736e7feae937a65983e49d2ab75e1559d35041f9878b7b7e51de91e4 /uv /usr/local/bin/uv
WORKDIR /app
# Exact, hash-checked versions (docker/requirements.txt; regenerate with `make docker-lock`).
# CPU PyTorch: Docker on a Mac cannot see the Apple GPU, and the CUDA wheels add ~3 GB. demucs 4.0.1: 4.1
# depends on `sphn`, which has no Linux ARM wheel; it runs the same htdemucs model.
COPY docker/requirements.txt docker/requirements-light.txt ./
RUN REQ=requirements-light.txt; [ "$WITH_DEMUCS" = "1" ] && REQ=requirements.txt; \
    uv pip install --system --require-hashes -r $REQ \
      --extra-index-url https://download.pytorch.org/whl/cpu --index-strategy unsafe-best-match
COPY pyproject.toml README.md ./
COPY src ./src
RUN uv pip install --system --no-deps --no-build-isolation .
# demucs 4.0.1 loads its model as a pickle and checks only 8 characters of the hash: the full hash is required here.
# (ADD applies its --chmod to the folders it creates too: that is why they exist beforehand.)
RUN mkdir -p /opt/models/torch/hub/checkpoints
ADD --checksum=sha256:8726e21a993978c7ba086d3872e7608d7d5bfca646ca4aca459ffda844faa8b4 --chmod=644 \
  https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/955717e8-8726e21a.th \
  /opt/models/torch/hub/checkpoints/955717e8-8726e21a.th
# htdemucs weights (~80 MB) inside the image: the first analysis downloads nothing.
RUN if [ "$WITH_DEMUCS" = "1" ]; then \
      python -c "from demucs.pretrained import get_model; get_model('htdemucs')" && \
      python -c "from decomposer.analyzers.beats import _tracker; _tracker()"; \
    fi
COPY --from=web /web/dist /app/web
# The model and the app are read-only for the user that serves the web.
RUN useradd --create-home --uid 1000 producer && mkdir -p /data /cache && chown producer /data /cache
USER producer
# As the final user: if it cannot read the models, fail here and not on the first analysis.
RUN if [ "$WITH_DEMUCS" = "1" ]; then \
      python -c "from decomposer.core.weights import load_demucs; from decomposer.analyzers.beats import _tracker; load_demucs(); _tracker()"; \
    fi
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')" || exit 1
CMD ["decomposer", "serve", "--host", "0.0.0.0", "--port", "8000", "--no-open"]
