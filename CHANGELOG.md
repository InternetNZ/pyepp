# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `EppCommunicator.login()` now accepts `new_password` to request password
  rotation on supported registries (RFC 5730 §2.9.1.1). The client caches
  the new password after a successful login and warns if a lost response
  leaves the outcome uncertain.
- The global CLI flag `--new-password` requests rotation on the first login
  only. After success, the CLI reminds you to update your stored password
  and uses the new password for shell reconnects.
- `--prompt-new-password` prompts after validation and before connecting.

### Security

- Dry-run previews mask bare and Unicode-prefixed login passwords. Malformed
  login XML and documents with DTDs are redacted in previews and debug logs.
- `login()` rejects invalid XML characters in new passwords. A lost rotation
  reply closes the connection and pauses automatic shell login attempts.

### Fixed

- Live `run` validates requests before connecting and rejects raw `<login>`
  commands because it authenticates automatically. Hello messages skip login.
- Shell prompts and errors appear below the submitted command and stay on
  stderr when `-f` redirects results.
- Simulated logins preserve credentials and extensions for live connections.
- Starting the shell with `--dry-run` now discards `--new-password` so
  `set dry-run off` cannot trigger an unintended password change.
- Removed the unrecognized `suggestion-mode` option from `pylintrc`, which
  made pylint emit an `E0015: Unrecognized option found` message on every
  run (the option was removed from pylint upstream).
- `helper.xml_pretty()` now calls `BeautifulSoup.decode(indent_level=0)`
  instead of the removed `pretty_print=True` argument (deprecated as of
  bs4 4.13.0), eliminating a `DeprecationWarning` during test runs. The
  rendered output is unchanged.
- Removed the redundant, deprecated `ssl.OP_NO_TLSv1 | ssl.OP_NO_TLSv1_1`
  options from the TLS context in `EppCommunicator.connect()`. The existing
  `minimum_version = TLSv1_2` setting already enforces the same TLS 1.2
  protocol floor, and the `OP_NO_TLS*` options raise a `DeprecationWarning`.

## [0.6.5] - 2026-12-08

### Added

- New exception `EppMalformedResponseException` (subclass of both
  `EppCommunicatorException` and `ValueError`), raised when a successful
  registry response lacks a mandatory element. It carries the full
  `EppResultData` so callers retain `raw_response` and
  `server_transaction_id` for reporting the problem to the registry, and
  it remains catchable as `ValueError` for backward compatibility. Exported
  from the package root.
- `Contact.info()`, `Domain.info()`, and `Host.info()` now raise
  `EppMalformedResponseException` when the `infData` response is missing
  (or carries an empty/whitespace-only value for) a mandatory identifier
  element: `<contact:id>` (RFC 5733 §3.1.2), `<domain:name>`
  (RFC 5731 §3.1.2), or `<host:name>` (RFC 5732 §3.1.2). Previously these
  silently returned `""`/`None` sentinels, violating the required `str`
  type contracts.

### Changed

- Optional fields in `DomainData`, `ContactData`, `PostalInfoData`,
  `AddressData`, and `HostData` now default to `None` instead of the
  empty-string `""` sentinel, so "field not provided" is distinguishable
  from an explicitly empty string (API review 2.2). Rendered XML is
  unchanged: `None` fields are omitted from commands, and most optional
  fields also omit explicitly-empty strings. The notable exception is
  street lines in `Contact.update()`, where `street_2=''` renders an empty
  element to clear a line; `Contact.create()` omits empty streets too,
  since there is nothing to clear.
- `Contact.update()` `add_status` and `remove_status` parameters now
  default to `None` instead of `""`.
- Fields returned by `info()` for data absent from the registry response
  are `None` (consistent with the new dataclass defaults).
