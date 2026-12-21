# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `EppCommunicator.login()` now accepts an optional `new_password` argument
  implementing the RFC 5730 §2.9.1.1 password rotation. When provided, the
  login command carries a `<newPW>` element asking the server to rotate the
  account password. On a successful response the new password becomes the
  cached credential (so automatic re-authentication on context re-entry uses
  it); on a definite rejection (e.g. `2200`) the previously cached
  credentials are left untouched and the rotation can be retried. If the
  server's reply is lost instead (timeout/disconnect), the cached
  credentials are likewise untouched, but the server-side rotation state is
  unknown — the server may have applied `<newPW>` before the reply was lost
  — so `login()` logs a warning that either password may currently be
  active. The warning is emitted through a dedicated logger pinned at
  WARNING level, so it reaches stderr even when the CLI's root logger is
  at its default ERROR level (emitted exactly once under `-v`/`-d`); it
  is suppressed on a definite rejection and when the login request never
  reached the server (e.g. `login()` called before `connect()`). The
  debug-logging mask already covered `<newPW>`, so the new
  password never leaks into logs. Note that server support for rotation is
  not universal: a server that does not implement `<newPW>` may reject the
  command or ignore it and authenticate with the old password (the protocol
  gives no signal distinguishing the two on success).
- The CLI now exposes password rotation via a global `--new-password` flag,
  which passes the new password to `EppCommunicator.login()` (`<newPW>`) on
  the session's first login. Rotation is one-shot: after a successful login
  the CLI-side credential is synced to the rotated password and the pending
  flag is cleared, so persistent shell reconnects and later commands do not
  re-rotate; a stderr confirmation then reminds the user to update their
  stored password (stdout stays parseable and the password itself is never
  printed). Empty values (e.g. from an unset shell variable) are rejected
  with a usage error, and commands or modes that never log in (`hello`,
  `--dry-run`) warn that the flag has no effect. The flag is deliberately
  CLI-only (no environment variable or profile key) so a stale value cannot
  silently rotate the password on later invocations, the shell scrubs it
  from its command history like `--password`, and the shell's
  `use <profile>` drops any pending rotation so it is never applied to a
  different account's credentials.

### Fixed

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
