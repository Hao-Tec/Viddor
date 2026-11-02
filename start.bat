@echo off
title Viddor - Universal Video Downloader
echo ======================================================
echo           VIDDOR - Universal Video Downloader
echo ======================================================
echo.

docker info >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Docker daemon is not running!
    echo Please launch Docker Desktop and try again.
    echo.
    pause
    exit /b 1
)

echo [*] Launching Viddor container...
docker compose up -d --build
if %errorlevel% neq 0 (
    echo [*] Docker Hub lookup skipped/offline. Starting from existing local image...
    docker compose up -d
)

if %errorlevel% equ 0 (
    echo.
    echo ======================================================
    echo [OK] Viddor is running!
    echo Open your browser at: http://localhost:8080
    echo Downloads directory:  %CD%\downloads
    echo ======================================================
    echo.
    echo Press any key to view live container logs, or close this window.
    pause >nul
    docker compose logs -f
) else (
    echo.
    echo [ERROR] Failed to start container. Check output above.
    pause
)
