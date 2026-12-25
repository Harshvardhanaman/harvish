# Security Policy — Harvish

Harvish handles both public portfolio data and private personal knowledge. Security is built into the architecture from day one.

## Core Security Rules

1. **Zero Secrets in Git:** API keys, database URLs, and OAuth tokens live strictly in local `.env` files or host environment variables—never in code, logs, or commits.
2. **Database-Level Privacy:** Access levels (`PUBLIC`, `FRIENDS`, `PRIVATE`, `SECRET`) are enforced inside SQL queries *before* retrieved text ever reaches the AI model. We never rely solely on prompts to hide private data.
3. **Least-Privilege Google Drive Access:** Drive sync is restricted to a single dedicated `Harvish/` folder ID using narrow OAuth scopes. Tokens are stored server-side only.
4. **Prompt Injection Defense:** Retrieved documents and user inputs are strictly separated from system instructions and treated as untrusted data.
5. **Quota Protection:** Public endpoints enforce input length limits and IP-based rate limiting to prevent API abuse.

## Reporting Issues

If you discover a security vulnerability in this repository, please do not open a public issue with sensitive details. Contact Harshvardhan Aman directly.
