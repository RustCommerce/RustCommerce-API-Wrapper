# Security

## Reporting a vulnerability

Please report it privately through the repository's security advisories, not in a public
issue.

## What the client does

- Treats the API description as untrusted data: bounded size and reference depth, paths
  under `/api/v1/` only, `servers` ignored.
- Sends credentials only to the configured address, over verified TLS.
- Keeps robot tokens in memory; stores a person's refresh token in the OS keyring, apart
  from `rcom`'s.
- Keeps secrets out of `repr`, exceptions and the cache.

## Your part

- Protect the robot key file. File permissions set by `keygen` do not apply on Windows.
- Give a robot only the scopes it needs.
