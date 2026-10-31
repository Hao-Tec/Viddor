#!/usr/bin/env bash
set -e

echo "======================================================"
echo "          VIDDOR - Universal Video Downloader         "
echo "======================================================"
echo ""

if ! docker info >/dev/null 2>&1; then
    echo "[ERROR] Docker is not running. Please start Docker and retry."
    exit 1
fi

echo "[*] Building and starting Viddor in Docker..."
docker compose up -d --build

echo ""
echo "======================================================"
echo "[OK] Viddor is running!"
echo "Open your browser at: http://localhost:8080"
echo "Downloads directory:  $(pwd)/downloads"
echo "======================================================"
echo ""
