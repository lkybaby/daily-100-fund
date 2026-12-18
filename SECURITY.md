# Security Policy

## Supported Versions

| Version | Supported |
| :--- | :---: |
| `0.1.x` / `main` | ✅ |

## Security Boundaries & Design

- **Read-Only / Dry-Run by Default**: `config/local.example.json` ships with `"live_enabled": false`. No live financial order can ever be submitted unless the user explicitly creates `config/local.json`, sets `"live_enabled": true`, and configures an external broker CLI (`aijijin`).
- **No Auto-Retry on Order Errors**: If a live broker order fails, times out, or returns an ambiguous result, execution aborts immediately without retrying.
- **Credential Isolation**: `config/local.json`, `data/`, and `logs/` are excluded via `.gitignore`. The optional public dashboard sync script (`scripts/sync_live_dashboard.py`) enforces a strict field whitelist and regex scan to prevent accidental leakage of account IDs, order IDs, tokens, or local paths.

## Reporting a Vulnerability

If you discover a security issue or accidental credential/data exposure, please **do not** open a public issue. Instead:

1. Use GitHub's private vulnerability reporting via the **Security → Advisories → Report a vulnerability** tab on [`cp3hxc/daily-100-fund`](https://github.com/cp3hxc/daily-100-fund/security/advisories/new); or
2. Contact the maintainer directly via GitHub (`@cp3hxc`).

We aim to acknowledge reports within 48 hours and ship a fix as quickly as possible.
