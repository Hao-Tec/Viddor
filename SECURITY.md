# Security Policy

## Supported Versions

Security fixes are applied to the latest release on the `master` branch and the `ghcr.io/hao-tec/viddor:latest` container image.

| Version | Supported |
| :--- | :--- |
| `master` / `latest` | :white_check_mark: |
| `1.0.x` | :white_check_mark: |

## Reporting a Vulnerability

If you discover a security vulnerability in Viddor, **please do not open a public GitHub issue**.

Instead, report it privately via **GitHub Security Advisories**:
1. Open the repository's **Security** tab on GitHub: https://github.com/Hao-Tec/Viddor/security/advisories
2. Click **Report a vulnerability** and provide:
   - A clear description of the issue and its impact
   - Steps to reproduce or a proof-of-concept
   - Any relevant logs, affected endpoints, or suggested fixes

We will acknowledge reports and work on a fix promptly.

## Self-Hosting Security Guidelines

Viddor is designed as a **personal, local-network (LAN) / self-hosted control plane**. Authentication is **off by default** for local convenience, and an optional built-in HTTP Basic Auth lock (`VIDDOR_AUTH`) is available when you need to restrict access.

- **Built-in Password / PIN Lock (`VIDDOR_AUTH`)**: Set `VIDDOR_AUTH` in your environment (`docker-compose.yml` or `docker run -e ...`) using either format:
  - **Username & Password:** `VIDDOR_AUTH=admin:your-strong-password` (both username and password must match).
  - **Password / PIN Only:** `VIDDOR_AUTH=your-password-or-pin` (any username is accepted; only the password/PIN is checked).
  - Verification uses constant-time comparison (`hmac.compare_digest`). `/api/health` and `/favicon.ico` remain open so Docker healthchecks keep working.
  - Because HTTP Basic Auth sends credentials in Base64, **always pair `VIDDOR_AUTH` with HTTPS** (via a reverse proxy or VPN) if accessing Viddor outside a trusted local network.
- **Same-Origin API Protection & SSRF Guard**: Cross-origin browser requests to `/api/*` are blocked unless they match the request's host or `ALLOWED_ORIGINS`. Loopback, link-local, metadata (`169.254.169.254`), and private IP URL targets are rejected by default (`ALLOW_PRIVATE_URLS=false`).
- **Do not expose plain HTTP port `8080` directly to the public internet.** If you need remote access, put Viddor behind a VPN (such as Tailscale or WireGuard) or a reverse proxy with HTTPS (such as Caddy, Nginx, Traefik, or Authelia).
- **Cookie Vault (`data/cookies.txt`)**: Session cookies stored in the Cookie Vault grant access to your logged-in accounts on sites you import. Restrict filesystem permissions on `./data` and never commit or share its contents.
- **Browser Sniffer Userscript (`viddor-sniffer.user.js`)**: Only install the userscript served directly from your own Viddor instance.
