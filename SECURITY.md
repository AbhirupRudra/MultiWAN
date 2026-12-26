# Security Policy

## Local-Only Design
- **No Cloud / No Telemetry:** MultiWAN does not phone home, collect analytics, or send your download links to any third-party server.
- **Loopback Browser Bridge:** The local HTTP listener binds strictly to `127.0.0.1:47890` so only local browser requests on your device can reach it.
- **Verified Official Releases:** Every official binary published on [GitHub Releases](https://github.com/AbhirupRudra/MultiWAN/releases) is accompanied by a `SHA256SUMS.txt` file verified automatically by `setup.ps1` and `setup.sh`.

## Reporting a Vulnerability
If you discover a security issue, please report it responsibly via [GitHub Security Advisories](https://github.com/AbhirupRudra/MultiWAN/security/advisories/new) or open a minimal issue requesting a private contact rather than posting exploit details publicly.
