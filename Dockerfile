FROM python:3.11-slim-bookworm

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    RUNNING_IN_DOCKER=true \
    DOWNLOAD_DIR=/downloads \
    DATA_DIR=/app/data \
    PORT=8080 \
    MAX_CONCURRENT=3

# Install system dependencies: ffmpeg (for audio/video merging), aria2, curl
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    aria2 \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install Deno JS runtime for yt-dlp EJS challenge solving
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno

# Set working directory
WORKDIR /app

# Install Python requirements
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy backend and frontend code
COPY backend/ ./backend/
COPY frontend/ ./frontend/

# Create persistent storage directories
RUN mkdir -p /downloads /app/data

# Expose Web UI and API port
EXPOSE 8080

# Health check
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD curl -f http://localhost:8080/api/storage || exit 1

# Start Viddor application
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8080"]
