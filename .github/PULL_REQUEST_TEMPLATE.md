## Summary
<!-- Briefly describe what this PR changes and why. -->

## Type of Change
- [ ] Bug fix
- [ ] New feature
- [ ] Performance / reliability improvement
- [ ] Documentation / config

## Checklist
- [ ] `python -m py_compile backend/app/*.py` passes
- [ ] `node --check` passes on modified JS / userscript files
- [ ] No external CDN dependencies added (UI remains offline / air-gapped)
- [ ] No cookies, `queue.json`, or downloaded media committed
- [ ] Tested locally (Docker or bare-metal) and confirmed `GET /api/health` returns `200`
