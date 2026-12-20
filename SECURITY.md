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

Viddor is designed as a **personal, local-network (LAN) / self-hosted control plane** with no built-in user authentication layer.

- **Do not expose port `8080` directly to the public internet.** If you need remote access, put Viddor behind a VPN (such as Tailscale or WireGuard) or a reverse proxy with HTTPS and authentication (such as Caddy, Nginx, Traefik, or Authelia).
- **Cookie Vault (`data/cookies.txt`)**: Session cookies stored in the Cookie Vault grant access to your logged-in accounts on sites you import. Restrict filesystem permissions on `./data` and never commit or share its contents.
- **Browser Sniffer Userscript (`viddor-sniffer.user.js`)**: Only install the userscript served directly from your own Viddor instance.
