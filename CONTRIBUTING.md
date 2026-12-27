# Contributing to Viddor

Thank you for considering contributing to **Viddor**! Bug reports, feature requests, documentation improvements, and pull requests are all welcome.

## Local Development Setup

### Option 1: Docker Compose (Recommended)
```bash
git clone https://github.com/Hao-Tec/Viddor.git
cd Viddor
docker compose up -d --build
```
The dashboard will be available at `http://localhost:8080`.

### Option 2: Bare-Metal Python
Requires **Python 3.11+**, **`ffmpeg`**, and optionally **`aria2`**.
```bash
pip install -r backend/requirements.txt
uvicorn backend.app.main:app --host 0.0.0.0 --port 8080 --reload
```

## Coding Conventions

- **Offline / Zero-CDN UI**: Do not add external CDN scripts, stylesheets, or font requests to `frontend/`. Keep frontend dependencies bundled inside `frontend/vendor/`.
- **Minimal, targeted changes**: Keep PRs focused on one logical fix or feature.
- **No sensitive data**: Never commit `data/cookies.txt`, `data/queue.json`, `data/queue.json.bak`, or files from `downloads/`.
- **Userscript updates**: When modifying `frontend/viddor-sniffer.user.js`, bump the `@version` header so Tampermonkey/Violentmonkey detects the update.
- **Cache busting**: When modifying `frontend/css/styles.css` or `frontend/js/*.js`, bump the corresponding `?v=` query parameter in `frontend/index.html`.

## Verification Before Opening a PR

Run the same syntax checks used in CI:

```bash
# Backend Python syntax check
python -m py_compile backend/app/*.py tests/*.py

# Backend regression test suite
python -m unittest discover -s tests -v
# (without local Python deps, run against the container using:
#  docker exec viddor mkdir -p /tmp/viddor_tests && docker cp tests/test_viddor_regression.py viddor:/tmp/viddor_tests/ && docker exec -e PYTHONPATH=/app viddor python3 -m unittest discover -s /tmp/viddor_tests -v && docker exec viddor rm -rf /tmp/viddor_tests)

# Frontend JavaScript syntax check
for f in frontend/js/*.js frontend/viddor-sniffer.user.js; do node --check "$f"; done
```

On Windows PowerShell:
```powershell
python -m py_compile (Get-ChildItem backend/app/*.py, tests/*.py).FullName
python -m unittest discover -s tests -v
foreach ($f in Get-ChildItem frontend/js/*.js, frontend/viddor-sniffer.user.js) { node --check $f.FullName }
```

If you changed Docker or runtime behavior, rebuild and verify the health endpoint:
```bash
docker compose up -d --build
curl -f http://localhost:8080/api/health
```

## Submitting a Pull Request

1. Fork the repository and create a branch from `master`.
2. Make your changes and verify them locally.
3. Open a Pull Request describing **what changed**, **why**, and **how you tested it**.
