"""
EPP Communicator Module
"""
# pylint: disable=too-many-lines

import copy
import math
import ssl
import socket
import struct
import logging
import re
from xml.parsers import expat
from dataclasses import dataclass, asdict, field, fields, is_dataclass
from enum import Enum
from typing import Optional, Any, Union, TYPE_CHECKING

from bs4 import BeautifulSoup

from pyepp.command_templates import (
    LOGOUT_XML,
    LOGIN_XML,
    HELLO_XML,
    get_compiled_template,
)

if TYPE_CHECKING:
    # Imported under TYPE_CHECKING for type annotation hints without runtime circular imports
    from pyepp.contact import Contact
    from pyepp.domain import Domain
    from pyepp.host import Host
    from pyepp.poll import Poll

LENGTH_FIELD_SIZE = 4
DEFAULT_MAX_MESSAGE_SIZE = 10 * 1024 * 1024  # 10 MiB limit to prevent DoS via memory exhaustion
DEFAULT_TIMEOUT = 10.0  # Default socket connection and transmission timeout in seconds
SOCKET_BUFFER_CHUNK_SIZE = 16384  # 16 KiB - matching standard TLS maximum record size

COMMAND_TAG_REGEX = re.compile(r"(?:^|:)command$")
RESPONSE_TAG_REGEX = re.compile(r"(?:^|:)response$")
RESULT_TAG_REGEX = re.compile(r"(?:^|:)result$")
TRID_TAG_REGEX = re.compile(r"(?:^|:)trID$")
CLTRID_TAG_REGEX = re.compile(r"(?:^|:)clTRID$")
SVTRID_TAG_REGEX = re.compile(r"(?:^|:)svTRID$")
ROID_TAG_REGEX = re.compile(r"(?:^|:)roid$")
XML_WHITESPACE_REGEX = re.compile(r"[ \t\n\r]+")

PASSWORD_TAG_FALLBACK_REGEX = re.compile(
    r"(?P<open><(?P<tag>(?:[\w.-]+:)?(?:pw|newPW))\b[^>]*>)(?:.*?(?P<close></(?P=tag)\s*>)|.*$)",
    re.IGNORECASE | re.DOTALL,
)
PASSWORD_TAG_REGEX = PASSWORD_TAG_FALLBACK_REGEX

# Dedicated child logger for the <newPW> rotation-state warning emitted by
# login(). The CLI pins the root logger at ERROR by default (see
# pyepp/cli/__main__.py), which would swallow a plain logging.warning() call.
# Pinning this child logger's own level at WARNING ensures the record is
# always created and then propagated to whatever handlers the application
# configured (e.g. the CLI's stderr handler), without touching the global
# (root) log level. No dedicated handler is attached and propagation stays
# enabled, so the message is emitted exactly once regardless of -v/-d.
rotation_logger = logging.getLogger("pyepp.rotation")
rotation_logger.setLevel(logging.WARNING)


def _is_sensitive_tag(name: str) -> bool:
    """
    Check if an XML element name corresponds to a sensitive password tag.

    :param str name: XML element tag name (with optional namespace prefix)
    :return: True if sensitive, False otherwise
    :rtype: bool
    """
    local_name = name.split(":")[-1]
    return local_name.lower() in ("pw", "newpw")


def _tag_text(elem: Optional[Any], tag_regex: re.Pattern, recursive: bool = True) -> Optional[str]:
    """Extract and normalize XML token text from child tag matching regex."""
    if elem is None:
        return None
    found = elem.find(tag_regex, recursive=recursive)
    if not found or not hasattr(found, "text") or not isinstance(found.text, str):
        return None
    trimmed = found.text.strip(" \t\n\r")
    return XML_WHITESPACE_REGEX.sub(" ", trimmed) if trimmed else None


def _find_tag_end(data: bytes, start_idx: int, max_idx: int) -> int:
    """
    Find the index immediately following the closing '>' of an opening tag.

    :param bytes data: Raw XML payload bytes
    :param int start_idx: Starting index of the opening tag
    :param int max_idx: Upper bound index to search within
    :return: Offset immediately following '>', or -1 if not found
    :rtype: int
    """
    in_quote = None
    for idx in range(start_idx, max_idx):
        char = data[idx : idx + 1]
        if in_quote:
            if char == in_quote:
                in_quote = None
        elif char in (b'"', b"'"):
            in_quote = char
        elif char == b">":
            return idx + 1
    return -1


def _mask_with_expat(data: bytes) -> Optional[bytes]:
    """
    Mask sensitive tags in XML using expat parser element boundaries.

    :param bytes data: Raw XML bytes
    :return: Masked XML bytes, or None if parsing fails
    :rtype: Optional[bytes]
    """
    stripped = data.lstrip()
    is_wrapped = False
    to_parse = data
    if not stripped.startswith(b"<?xml"):
        to_parse = b"<root>" + data + b"</root>"
        is_wrapped = True

    parser = expat.ParserCreate()
    replacements = []
    stack = []

    def start_element(name, _attrs):
        if _is_sensitive_tag(name):
            stack.append((name, parser.CurrentByteIndex))

    def end_element(name):
        end_tag_start = parser.CurrentByteIndex
        if stack and stack[-1][0] == name:
            _, start_idx = stack.pop()
            tag_end = _find_tag_end(to_parse, start_idx, end_tag_start)
            if tag_end != -1 and not to_parse[start_idx:tag_end].rstrip().endswith(b"/>"):
                replacements.append((tag_end, end_tag_start))

    parser.StartElementHandler = start_element
    parser.EndElementHandler = end_element

    try:
        parser.Parse(to_parse, True)
    except (expat.ExpatError, ValueError):
        return None

    if not replacements:
        return data

    outermost_replacements = []
    for start, end in sorted(replacements):
        if not outermost_replacements or end > outermost_replacements[-1][1]:
            outermost_replacements.append((start, end))

    out = to_parse
    for start, end in reversed(outermost_replacements):
        out = out[:start] + b"***" + out[end:]

    if is_wrapped:
        out = out[len(b"<root>") : -len(b"</root>")]
    return out


def mask_sensitive_xml(xml_content: Union[str, bytes, Any]) -> str:
    """
    Mask sensitive XML elements like passwords prior to logging.

    :param xml_content: XML payload in string or bytes
    :return: XML string with masked sensitive fields
    :rtype: str
    """
    if isinstance(xml_content, bytes):
        raw_bytes = xml_content
    else:
        raw_bytes = str(xml_content).encode("utf-8", errors="replace")

    masked_bytes = _mask_with_expat(raw_bytes)
    if masked_bytes is not None:
        return masked_bytes.decode("utf-8", errors="replace")

    content_str = raw_bytes.decode("utf-8", errors="replace")

    def repl(match):
        close = match.group("close") or ""
        return match.group("open") + "***" + close

    return PASSWORD_TAG_FALLBACK_REGEX.sub(repl, content_str)


class EppCommunicatorException(Exception):
    """
    EPP communicator exception.
    """


class EppResultCode(Enum):
    """
    EPP result codes enumeration.
    """

    SUCCESS = 1000
    SUCCESS_ACTION_PENDING = 1001
    SUCCESS_NO_MESSAGE = 1300
    SUCCESS_ACK_TO_DEQUEUE = 1301
    SUCCESS_END_SESSION = 1500
    UNKNOWN_COMMAND = 2000
    COMMAND_SYNTAX_ERROR = 2001
    COMMAND_USE_ERROR = 2002
    REQUIRED_PARAMETER_MISSING = 2003
    PARAMETER_RANGE_ERROR = 2004
    PARAMETER_SYNTAX_ERROR = 2005
    UNIMPLEMENTED_PROTOCOL_VERSION = 2100
    UNIMPLEMENTED_COMMAND = 2101
    UNIMPLEMENTED_OPTION = 2102
    UNIMPLEMENTED_EXTENSION = 2103
    BILLING_FAILURE = 2104
    OBJECT_NOT_ELIGIBLE_FOR_RENEWAL = 2105
    OBJECT_NOT_ELIGIBLE_FOR_TRANSFER = 2106
    AUTHENTICATION_ERROR = 2200
    AUTHORIZATION_ERROR = 2201
    INVALID_AUTHORIZATION_INFORMATION = 2202
    OBJECT_PENDING_TRANSFER = 2300
    OBJECT_NOT_PENDING_TRANSFER = 2301
    OBJECT_EXISTS = 2302
    OBJECT_DOES_NOT_EXIST = 2303
    OBJECT_STATUS_PROHIBITS_OPERATION = 2304
    OBJECT_ASSOCIATION_PROHIBITS_OPERATION = 2305
    PARAMETER_VALUE_POLICY_ERROR = 2306
    UNIMPLEMENTED_OBJECT_SERVICE = 2307
    DATA_MANAGEMENT_POLICY_VIOLATION = 2308
    COMMAND_FAILED = 2400
    COMMAND_FAILED_CLOSING_CONNECTION = 2500
    AUTHENTICATION_ERROR_CLOSING_CONNECTION = 2501
    SESSION_LIMIT_EXCEEDED_CLOSING_CONNECTION = 2502


def get_format_32() -> str:
    """
    Get the size of C integers. We need 32 bits unsigned.

    From http://www.bortzmeyer.org/4934.html
    """
    return ">I"


def _convert_dataclass_value(val: Any) -> Any:
    """
    Recursively convert dataclass instances to dictionaries.

    :param val: Value to convert
    :return: Converted value without dataclass instances
    """
    if is_dataclass(val) and not isinstance(val, type):
        return asdict(val)
    if isinstance(val, tuple) and hasattr(val, "_fields"):
        return type(val)(*(_convert_dataclass_value(v) for v in val))
    if isinstance(val, (list, tuple)):
        return type(val)(_convert_dataclass_value(v) for v in val)
    if isinstance(val, dict):
        return {k: _convert_dataclass_value(v) for k, v in val.items()}
    return copy.deepcopy(val)


# pylint: disable=too-many-instance-attributes
@dataclass
class EppResultData:
    """Epp result data structure."""

    code: int
    message: str
    raw_response: str
    result_data: Any
    reason: Optional[str] = None
    client_transaction_id: Optional[str] = None
    server_transaction_id: Optional[str] = None
    repository_object_id: Optional[str] = None
    dry_run: bool = False  # True if the command was executed offline in dry-run mode
    parsed_xml: Optional[BeautifulSoup] = field(default=None, compare=False, repr=False)

    def __post_init__(self):
        # Normalize bytes/bytearray payloads to UTF-8 str so raw_response has a consistent
        # runtime type across live socket responses and dry-run results, and remains
        # JSON-serializable in to_dict(). Parse BeautifulSoup from raw bytes first so
        # any byte-level XML encoding declaration is respected before decoding.
        if isinstance(self.raw_response, (bytes, bytearray)):
            raw_bytes = bytes(self.raw_response)
            if self.parsed_xml is None and raw_bytes and not self.dry_run:
                try:
                    self.parsed_xml = BeautifulSoup(raw_bytes, "xml")
                except Exception as exc:  # pylint: disable=broad-exception-caught
                    logging.debug("Could not parse XML in EppResultData: %s", exc)
            self.raw_response = raw_bytes.decode("utf-8", errors="replace")
        elif self.parsed_xml is None and self.raw_response and not self.dry_run:
            try:
                self.parsed_xml = BeautifulSoup(self.raw_response, "xml")
            except Exception as exc:  # pylint: disable=broad-exception-caught
                logging.debug("Could not parse XML in EppResultData: %s", exc)

    def __setitem__(self, key, value):
        self.__dict__[key] = value

    def __getitem__(self, key):
        return self.__dict__[key]

    def __len__(self):
        return len(self.__dict__)

    def to_dict(self) -> dict:
        """Convert an EppResultData object to a dictionary."""
        return {
            f.name: _convert_dataclass_value(getattr(self, f.name))
            for f in fields(self)
            if f.name != "parsed_xml"
        }


class EppDryRunException(EppCommunicatorException):
    """Exception raised or used to represent dry-run execution."""

    def __init__(self, cmd: str, result: Optional[EppResultData] = None) -> None:
        self.cmd = cmd
        self.result = result
        super().__init__(f"Dry run: {cmd}")


class EppTransactionMismatchException(EppCommunicatorException):
    """Exception raised when response client transaction ID does not match request transaction ID."""

    def __init__(
        self,
        message: str,
        expected_transaction_id: Optional[str] = None,
        received_transaction_id: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.expected_transaction_id = expected_transaction_id
        self.received_transaction_id = received_transaction_id


class EppMalformedResponseException(EppCommunicatorException, ValueError):
    """Exception raised when a successful registry response lacks a mandatory element.

    Distinguishes malformed server data from invalid caller input (plain ValueError)
    and carries the full result so callers can still inspect raw_response and
    server_transaction_id when reporting the problem to the registry. It also
    subclasses ValueError so existing ``except ValueError`` handlers keep working.
    """

    def __init__(self, message: str, result: Optional[EppResultData] = None) -> None:
        super().__init__(message)
        self.result = result


def _create_connection(
    address: tuple[str, int], timeout: float
) -> socket.socket:
    """Establish a dual-stack TCP socket with deterministic cleanup on BaseException.

    RFC 5734 §2 specifies transport over TCP. Standard library socket.create_connection
    iterates getaddrinfo results but only catches OSError. If a BaseException (e.g.
    KeyboardInterrupt / SIGINT or SystemExit) occurs while connecting a candidate
    socket, socket.create_connection aborts without closing that candidate socket.
    Because the caller does not yet hold a reference to the candidate socket, it
    would leak an open file descriptor.

    This helper iterates through all resolved dual-stack (IPv4/IPv6) addresses and
    guarantees that any candidate socket is deterministically closed if interrupted
    by BaseException or on connection error before moving to the next candidate.
    """
    host, port = address
    err = None
    for af, socktype, proto, _, sa in socket.getaddrinfo(
        host, port, 0, socket.SOCK_STREAM
    ):
        sock = None
        try:
            sock = socket.socket(af, socktype, proto)
            sock.settimeout(timeout)
            sock.connect(sa)
            return sock
        except OSError as exc:
            err = exc
            if sock is not None:
                sock.close()
        except BaseException:
            if sock is not None:
                sock.close()
            raise
    if err is not None:
        raise err
    raise OSError(f"getaddrinfo({host!r}, {port}) returned empty address list")


# pylint: disable=too-many-instance-attributes
class EppCommunicator:
    """
    An EPP client for connecting to EPP server.
    """

    # Sub-client backing attributes for unified facade (lazy initialized per instance)
    _domain: Optional["Domain"] = None
    _contact: Optional["Contact"] = None
    _host: Optional["Host"] = None
    _poll: Optional["Poll"] = None

    # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-branches
    def __init__(
        self,
        server: Optional[str] = None,
        port: Optional[Union[str, int]] = None,
        client_cert: Optional[str] = None,
        client_key: Optional[str] = None,
        dry_run: Optional[bool] = None,
        max_message_size: int = DEFAULT_MAX_MESSAGE_SIZE,
        user: Optional[str] = None,
        password: Optional[str] = None,
        extensions: Optional[list[str]] = None,
        profile: Optional[Union[str, Any]] = None,
        config_file: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> None:
        """
        :param server: EPP server to connect to.
        :param port: EPP port to connect to.
        :param client_cert: Path to client certificate
        :param client_key: Path to client key
        :param dry_run: dry run the request
        :param max_message_size: Maximum allowed message size in bytes (DoS protection)
        :param user: Optional EPP username for automatic login in context manager
        :param password: Optional EPP password for automatic login in context manager
        :param extensions: Optional list of extension URIs for login
        :param profile: Optional profile name or Profile instance to load configuration from
        :param config_file: Optional path to config.ini file for profile lookup
        :param timeout: Optional socket connection and read/write timeout in seconds (defaults to 10.0)
        """
        prof_obj = None
        if profile is not None:
            if isinstance(profile, str):
                from pyepp.profiles import load_profile  # pylint: disable=import-outside-toplevel

                prof_obj = load_profile(profile, config_file=config_file)
            else:
                prof_obj = profile

            if server is None and getattr(prof_obj, "server", None):
                server = prof_obj.server
            # Only use profile port if port was not explicitly specified by the caller.
            # Defaulting port parameter to None allows callers to explicitly pass
            # port="700" (or port=700) to override profiles that configure non-700 ports.
            if port is None and getattr(prof_obj, "port", None):
                port = prof_obj.port
            if user is None and getattr(prof_obj, "user", None):
                user = prof_obj.user
            if password is None and getattr(prof_obj, "password", None):
                password = prof_obj.password
            if client_cert is None and getattr(prof_obj, "client_cert", None):
                client_cert = prof_obj.client_cert
            if client_key is None and getattr(prof_obj, "client_key", None):
                client_key = prof_obj.client_key
            if extensions is None and getattr(prof_obj, "extensions", None):
                extensions = list(prof_obj.extensions)
            # Defaulting dry_run to None allows callers to explicitly pass dry_run=False
            # to override profiles where dry_run is configured as True.
            if dry_run is None and getattr(prof_obj, "dry_run", False):
                dry_run = prof_obj.dry_run
            if timeout is None and getattr(prof_obj, "timeout", None) is not None:
                timeout = prof_obj.timeout

        self.profile = prof_obj
        self._server = server
        self._port = str(port) if port else "700"
        self._user = user
        self._password = password
        self._extensions = extensions or []
        self._client_cert = client_cert
        self._client_key = client_key

        self._dry_run = bool(dry_run)
        self._max_message_size = max_message_size
        if timeout is not None:
            if (
                isinstance(timeout, bool)
                or not isinstance(timeout, (int, float))
                or not math.isfinite(float(timeout))
                or float(timeout) <= 0
            ):
                raise ValueError("Timeout must be a positive finite number.")
            self._timeout = float(timeout)
        else:
            self._timeout = DEFAULT_TIMEOUT

        self._format_32 = get_format_32()

        self._context = None
        self._socket = None
        self._ssl_socket = None
        self.greeting = None
        self._logged_in = False
        self._last_logout_error: Optional[Exception] = None

    @classmethod
    def from_profile(
        cls,
        profile_name: str = "default",
        config_file: Optional[str] = None,
        **overrides: Any,
    ) -> "EppCommunicator":
        """
        Create an EppCommunicator instance configured from a profile in config.ini.

        :param profile_name: Name of profile (e.g. 'default', 'ote', 'prod').
        :param config_file: Optional explicit path to config.ini file.
        :param overrides: Keyword argument overrides for EppCommunicator.
        :return: Configured EppCommunicator instance.
        """
        from pyepp.profiles import load_profile  # pylint: disable=import-outside-toplevel

        profile = load_profile(profile_name, config_file=config_file)
        return profile.create_communicator(**overrides)

    def __repr__(self) -> str:
        """Safe string representation masking sensitive credentials."""
        return (
            f"<{self.__class__.__name__} "
            f"server={self._server!r} port={self._port!r} "
            f"user={self._user!r} logged_in={self._logged_in} "
            f"dry_run={self._dry_run}>"
        )

    def __enter__(self) -> "EppCommunicator":
        """
        Enter runtime context, establishing connection and logging in if credentials exist.

        :return: Connected (and optionally authenticated) EppCommunicator instance.
        :rtype: EppCommunicator
        :raises EppCommunicatorException: If connection or authentication fails.
        """
        self._last_logout_error = None
        try:
            if not self.is_connected:
                self.connect()

            if self._user and self._password and not self._logged_in:
                self.login(self._user, self._password, self._extensions)
        except BaseException:
            self.disconnect()
            raise

        return self

    def __exit__(
        self,
        exc_type: Optional[type],
        exc_val: Optional[BaseException],
        exc_tb: Optional[Any],
    ) -> bool:
        """
        Exit runtime context, cleanly logging out and closing connection.

        :param exc_type: Exception class if raised within context.
        :param exc_val: Exception instance if raised within context.
        :param exc_tb: Traceback object if raised within context.
        :return: False to allow any exception raised within the context to propagate.
        :rtype: bool
        """
        try:
            if self._logged_in:
                res = self.logout()
                code = getattr(res, "code", None)
                if isinstance(code, int) and code not in (
                    EppResultCode.SUCCESS_END_SESSION.value,
                    EppResultCode.SUCCESS.value,
                ):
                    reason = f" - {res.reason}" if getattr(res, "reason", None) else ""
                    msg = getattr(res, "message", "Command failed")
                    raise EppCommunicatorException(f"Logout failed with code {code}: {msg}{reason}")
        except Exception as exc:  # pylint: disable=broad-exception-caught
            self._last_logout_error = exc
            if exc_type is None:
                logging.warning("Logout failed during context exit cleanup: %s", exc)
            else:
                logging.debug(
                    "Error during EppCommunicator context exit cleanup while handling exception: %s", exc
                )
        finally:
            self.disconnect()

        return False

    @property
    def last_logout_error(self) -> Optional[Exception]:
        """Exception encountered during the most recent context manager logout, if any."""
        return self._last_logout_error

    @property
    def user(self) -> Optional[str]:
        """User property."""
        return self._user

    @property
    def extensions(self) -> list[str]:
        """Extensions property."""
        return list(getattr(self, "_extensions", []))

    @property
    def is_logged_in(self) -> bool:
        """Check if the client has an active authenticated session."""
        return self._logged_in

    @property
    def is_connected(self) -> bool:
        """Check if the transport connection is established."""
        if self._dry_run:
            return self.greeting is not None
        return self._ssl_socket is not None

    @property
    def timeout(self) -> float:
        """Socket connection and transmission timeout in seconds."""
        return self._timeout

    @property
    def domain(self) -> "Domain":
        """
        Lazy-initialized Domain sub-client for domain mapping operations.

        :return: Domain command instance bound to this communicator.
        """
        if self._domain is None:
            # Lazy import to avoid circular dependency:
            # epp.py -> domain.py -> base_command.py -> epp.py
            from pyepp.domain import Domain  # pylint: disable=import-outside-toplevel

            self._domain = Domain(self)
        return self._domain

    @property
    def contact(self) -> "Contact":
        """
        Lazy-initialized Contact sub-client for contact mapping operations.

        :return: Contact command instance bound to this communicator.
        """
        if self._contact is None:
            # Lazy import to avoid circular dependency:
            # epp.py -> contact.py -> base_command.py -> epp.py
            from pyepp.contact import Contact  # pylint: disable=import-outside-toplevel

            self._contact = Contact(self)
        return self._contact

    @property
    def host(self) -> "Host":
        """
        Lazy-initialized Host sub-client for host mapping operations.

        :return: Host command instance bound to this communicator.
        """
        if self._host is None:
            # Lazy import to avoid circular dependency:
            # epp.py -> host.py -> base_command.py -> epp.py
            from pyepp.host import Host  # pylint: disable=import-outside-toplevel

            self._host = Host(self)
        return self._host

    @property
    def poll(self) -> "Poll":
        """
        Lazy-initialized Poll sub-client for service message queue operations.

        :return: Poll command instance bound to this communicator.
        """
        if self._poll is None:
            # Lazy import to avoid circular dependency:
            # epp.py -> poll.py -> base_command.py -> epp.py
            from pyepp.poll import Poll  # pylint: disable=import-outside-toplevel

            self._poll = Poll(self)
        return self._poll

    def _unpack_data(self, data: bytes) -> int:
        """Unpack 32-bit unsigned integer data from bytes."""
        return struct.unpack(self._format_32, data)[0]

    def _pack_data(self, data: int) -> bytes:
        """Pack 32-bit unsigned integer data into bytes."""
        return struct.pack(self._format_32, data)

    def _read_from_socket(self, size: int, use_read: bool = False) -> bytes:
        """
        Read up to size bytes from the socket.

        :param int size: Maximum number of bytes to read
        :param bool use_read: If True, prefer socket.read over socket.recv
        :return: Bytes read from socket
        :rtype: bytes
        """
        if use_read:
            if hasattr(self._ssl_socket, "read"):
                return self._ssl_socket.read(size)
            if hasattr(self._ssl_socket, "recv"):
                return self._ssl_socket.recv(size)
        else:
            if hasattr(self._ssl_socket, "recv"):
                return self._ssl_socket.recv(size)
            if hasattr(self._ssl_socket, "read"):
                return self._ssl_socket.read(size)

        raise EppCommunicatorException("Socket has neither read nor recv method.")

    def _read_exact(self, num_bytes: int, use_read: bool = False) -> Optional[bytes]:
        """
        Read exactly num_bytes from the socket.

        :param int num_bytes: Number of bytes to read
        :param bool use_read: If True, prefer socket.read over socket.recv
        :return: Bytes read from socket, or None if connection closed before any bytes received
        :rtype: Optional[bytes]
        :raises EppCommunicatorException: If connection closes prematurely or socket error occurs
        """
        if self._ssl_socket is None:
            raise EppCommunicatorException("Socket connection is not established.")

        if num_bytes < 0:
            raise EppCommunicatorException(f"Invalid byte count requested: {num_bytes}")

        if num_bytes == 0:
            return b""

        buffer = bytearray()
        while len(buffer) < num_bytes:
            remaining = num_bytes - len(buffer)
            to_read = min(remaining, SOCKET_BUFFER_CHUNK_SIZE)
            try:
                chunk = self._read_from_socket(to_read, use_read=use_read)
            except (socket.timeout, TimeoutError) as exc:
                self.disconnect()
                raise EppCommunicatorException(
                    f"Socket timed out while receiving data: {exc}"
                ) from exc
            except ssl.SSLZeroReturnError:
                chunk = b""
            except ssl.SSLError as exc:
                self.disconnect()
                raise EppCommunicatorException(
                    f"SSL error while receiving data: {exc}"
                ) from exc
            except OSError as exc:
                self.disconnect()
                raise EppCommunicatorException(
                    f"Connection error while receiving data: {exc}"
                ) from exc

            if not chunk or len(chunk) == 0:
                if len(buffer) == 0:
                    return None
                self.disconnect()
                raise EppCommunicatorException(
                    f"Connection closed prematurely after {len(buffer)}/{num_bytes} bytes"
                )

            buffer.extend(chunk)
            logging.debug("Received %s/%s bytes", len(buffer), num_bytes)

        return bytes(buffer)

    def _read(self) -> Optional[bytes]:
        """
        Read the response from the socket.

        :return: Response
        :rtype: Optional[bytes]
        :raises EppCommunicatorException: If socket connection is invalid, header is malformed,
            or message size exceeds limit
        """
        if self._ssl_socket is None:
            raise EppCommunicatorException("Socket connection is not established.")

        length_header = self._read_exact(LENGTH_FIELD_SIZE, use_read=True)
        if length_header is None:
            return None

        total_length = self._unpack_data(length_header)
        if total_length < LENGTH_FIELD_SIZE:
            self.disconnect()
            raise EppCommunicatorException(
                f"Invalid EPP message length header: {total_length} bytes "
                f"(minimum is {LENGTH_FIELD_SIZE} bytes)"
            )

        max_size = getattr(self, "_max_message_size", DEFAULT_MAX_MESSAGE_SIZE)
        if total_length > max_size:
            self.disconnect()
            raise EppCommunicatorException(
                f"EPP message length {total_length} exceeds maximum allowed size "
                f"({max_size} bytes)"
            )

        total_bytes = total_length - LENGTH_FIELD_SIZE
        return self._read_exact(total_bytes, use_read=False)

    def _write(self, xml: str) -> int:
        """
        Send formatted XML over TLS connection per RFC 5734 §4 framing.

        Frames data with a 4-byte unsigned network-endian length header and appends CRLF.
        Sends header and payload in a single atomic sendall() buffer to minimize syscalls
        and avoid splitting across multiple TLS records or TCP segments.

        :param str xml: XML Command

        :return: Number of send bytes
        :rtype: int
        :raises EppCommunicatorException: If socket is not connected or send fails
        """
        if self._ssl_socket is None:
            raise EppCommunicatorException("Socket connection is not established.")

        # Per RFC 5734 §4, the 4-byte length header represents the total size
        # of the data unit in octets, including the 4 octets of the length field itself.
        # PyEPP appends CRLF (2 octets) per EPP client convention; the header length
        # reflects len(xml_bytes) + LENGTH_FIELD_SIZE.
        xml_bytes = xml.encode("utf-8") + b"\r\n"
        length = self._pack_data(len(xml_bytes) + LENGTH_FIELD_SIZE)
        payload = length + xml_bytes

        try:
            self._ssl_socket.sendall(payload)
        except (socket.timeout, TimeoutError) as exc:
            self.disconnect()
            raise EppCommunicatorException(
                f"Socket timed out while sending data: {exc}"
            ) from exc
        except ssl.SSLError as exc:
            self.disconnect()
            raise EppCommunicatorException(
                f"SSL error while sending data: {exc}"
            ) from exc
        except OSError as exc:
            self.disconnect()
            raise EppCommunicatorException(
                f"Connection error while sending data: {exc}"
            ) from exc

        logging.debug("Sent %s bytes", len(xml_bytes))
        return len(xml_bytes)

    def _execute_command(self, cmd: str) -> bytes:
        """
        Execute the command. Sending the request to the server and receive the response.

        :param str cmd: XML command

        :return: Response
        :rtype: bytes
        """

        # In dry-run mode, return the command bytes without transmitting over the network
        if self._dry_run:
            logging.debug(
                "Dry run - command not sent to server:\n%s", mask_sensitive_xml(cmd)
            )
            return cmd.encode("utf-8")

        logging.debug("Sending xml to server :\n%s", mask_sensitive_xml(cmd))

        self._write(cmd)

        response = self._read()
        if response is None:
            self.disconnect()
            raise EppCommunicatorException("Cannot connect to server. Please re-login!")

        logging.debug(
            "Received xml response from server :\n%s", mask_sensitive_xml(response)
        )

        return response

    def connect(self) -> bytes:
        """
        Initial connect to the server.

        :return: Greeting message
        :rtype: bytes

        :raises EppCommunicatorException: When there is any errors
        """
        self._logged_in = False
        if self.is_connected:
            self.disconnect()

        # In dry-run mode, bypass socket and TLS handshake and simulate a server greeting
        if self._dry_run:
            logging.debug("Dry run - skipping network connection")
            self.greeting = (
                b'<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
                b"<greeting><svID>DryRun</svID></greeting></epp>"
            )
            return self.greeting

        if not self._server:
            raise EppCommunicatorException(
                "EPP server hostname is required to connect. Specify server or use a configured profile."
            )

        try:
            self._context = ssl.create_default_context()
            # Enforce a TLS 1.2 protocol floor, which already rejects obsolete
            # TLS 1.0/1.1 servers. The equivalent ssl.OP_NO_TLSv1/OP_NO_TLSv1_1
            # options are deprecated (Python DeprecationWarning) and redundant
            # once minimum_version is set, so they are not used here.
            self._context.minimum_version = ssl.TLSVersion.TLSv1_2
            self._context.load_default_certs()
            if self._client_cert and self._client_key:
                self._context.load_cert_chain(
                    certfile=self._client_cert, keyfile=self._client_key
                )
            # RFC 5734 §2: Establish dual-stack TCP socket (IPv4/IPv6) with configurable timeout.
            # _create_connection resolves and attempts all IPv6 and IPv4 addresses automatically,
            # ensuring candidate sockets are deterministically closed on BaseException (e.g. SIGINT).
            # Strip RFC 3986 bracket framing if provided (e.g. "[2001:db8::1]" -> "2001:db8::1").
            server_host = (
                self._server[1:-1]
                if self._server.startswith("[") and self._server.endswith("]")
                else self._server
            )
            self._socket = _create_connection(
                (server_host, int(self._port)), timeout=self._timeout
            )
            self._ssl_socket = self._context.wrap_socket(
                self._socket, server_hostname=server_host
            )
            self._ssl_socket.settimeout(self._timeout)
            self.greeting = self._read()
            if self.greeting is None:
                raise EppCommunicatorException(
                    "Connection closed by server before sending EPP greeting."
                )
            logging.debug("Received greeting from server:\n%s", self.greeting)
            return self.greeting
        except Exception as ex:
            self.disconnect()
            logging.error("Could not setup a secure connection. %s", str(ex))
            raise EppCommunicatorException(
                "Could not setup a secure connection"
            ) from ex
        except BaseException:
            self.disconnect()
            raise

    @staticmethod
    def _extract_login_info(
        cmd: str,
    ) -> Optional[tuple[Optional[str], Optional[str], list[str]]]:
        """Check if cmd is an EPP <login> command and extract user, password, extensions if present."""
        if "login" not in cmd:
            return None
        try:
            cmd_elem = BeautifulSoup(cmd, "xml").find("command")
            login_elem = cmd_elem.find("login", recursive=False) if cmd_elem else None
            if not login_elem:
                return None
            clid = login_elem.find("clID")
            user = clid.text.strip() if clid and clid.text else None
            pw_elem = login_elem.find("newPW") or login_elem.find("pw")
            password = pw_elem.text if pw_elem and pw_elem.text is not None else None
            ext_uris = [
                ext.text.strip()
                for ext in login_elem.find_all("extURI")
                if ext.text and ext.text.strip()
            ]
            return user, password, ext_uris
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logging.debug("Could not inspect command for login: %s", exc)
            return None

    @staticmethod
    def _is_logout_command(cmd: str) -> bool:
        """Check if cmd is an EPP <logout> command."""
        if "logout" not in cmd:
            return False
        try:
            cmd_elem = BeautifulSoup(cmd, "xml").find("command")
            return bool(cmd_elem and cmd_elem.find("logout", recursive=False))
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logging.debug("Could not inspect command for logout: %s", exc)
            return False

    def _sync_login_state(self, cmd: str, code: int) -> None:
        """
        Synchronize internal session state if command was an EPP login command.

        :param str cmd: EPP XML command string
        :param int code: EPP response result code
        """
        login_info = self._extract_login_info(cmd)
        if login_info is None:
            return

        if code == EppResultCode.SUCCESS.value:
            login_user, login_pass, ext_uris = login_info
            self._logged_in = True
            if login_user is not None:
                self._user = login_user
            if login_pass is not None:
                self._password = login_pass
            self._extensions = ext_uris

    @staticmethod
    def _extract_client_transaction_id(cmd: Union[str, bytes]) -> Optional[str]:
        """
        Extract client transaction ID (clTRID) from an EPP command XML if present.

        :param cmd: EPP XML command string or bytes
        :return: Client transaction ID string, or None if not present
        :rtype: Optional[str]
        """
        if not cmd:
            return None
        if isinstance(cmd, bytes):
            try:
                cmd = cmd.decode("utf-8")
            except Exception as exc:  # pylint: disable=broad-exception-caught
                logging.debug("Could not decode command bytes: %s", exc)
                return None
        if "clTRID" not in cmd:
            return None
        try:
            xml_cmd = BeautifulSoup(cmd, "xml")
            command_elem = xml_cmd.find(COMMAND_TAG_REGEX)
            if not command_elem:
                return None
            return _tag_text(command_elem, CLTRID_TAG_REGEX, recursive=False)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logging.debug("Could not parse clTRID from command: %s", exc)
        return None

    def _execute_dry_run(self, cmd: str) -> EppResultData:
        """
        Execute command in dry-run mode without sending to server.

        :param str cmd: XML Command
        :return: Result object
        :rtype: EppResultData
        """
        raw_response = self._execute_command(cmd).decode("utf-8")
        client_transaction_id = self._extract_client_transaction_id(raw_response)
        xml_cmd = None
        try:
            xml_cmd = BeautifulSoup(raw_response, "xml")
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logging.debug("Could not parse clTRID in dry run: %s", exc)

        if self._is_logout_command(cmd):
            self.disconnect()
        else:
            self._sync_login_state(cmd, EppResultCode.SUCCESS.value)

        # Return simulated success result with dry_run flag set to True
        return EppResultData(
            code=EppResultCode.SUCCESS.value,
            message="Dry run",
            reason=None,
            raw_response=raw_response,
            client_transaction_id=client_transaction_id,
            server_transaction_id=None,
            repository_object_id=None,
            result_data=None,
            dry_run=True,
            parsed_xml=xml_cmd,
        )

    def _parse_response(
        self, raw_response: Union[bytes, str], expected_trid: Optional[str], cmd: str
    ) -> EppResultData:
        """Parse raw XML server response into EppResultData and validate clTRID."""
        xml_response = BeautifulSoup(raw_response, "xml")
        response = xml_response.find("response") or xml_response.find(RESPONSE_TAG_REGEX)
        result = xml_response.find("result") or xml_response.find(RESULT_TAG_REGEX)
        message = result.find("msg").string if result and result.find("msg") else None

        try:
            code = int(result.get("code"))
        except (AttributeError, TypeError) as exc:
            raise EppCommunicatorException("Could not get result code.") from exc

        reason = None
        if code not in (EppResultCode.SUCCESS.value, EppResultCode.SUCCESS_END_SESSION.value):
            reason = result.find("reason").string if result and result.find("reason") else None

        scope = response.find(TRID_TAG_REGEX, recursive=False) if response else None
        client_transaction_id = _tag_text(scope, CLTRID_TAG_REGEX, recursive=False)
        server_transaction_id = _tag_text(scope, SVTRID_TAG_REGEX, recursive=False)
        repository_object_id = _tag_text(response, ROID_TAG_REGEX)

        if expected_trid is not None and client_transaction_id != expected_trid:
            self.disconnect()
            raise EppTransactionMismatchException(
                f"Client transaction ID mismatch: expected '{expected_trid}', "
                f"received '{client_transaction_id}'",
                expected_transaction_id=expected_trid,
                received_transaction_id=client_transaction_id,
            )

        if self._is_logout_command(cmd) or code in (
            EppResultCode.SUCCESS_END_SESSION.value,
            EppResultCode.COMMAND_FAILED_CLOSING_CONNECTION.value,
            EppResultCode.AUTHENTICATION_ERROR_CLOSING_CONNECTION.value,
            EppResultCode.SESSION_LIMIT_EXCEEDED_CLOSING_CONNECTION.value,
        ):
            self.disconnect()

        self._sync_login_state(cmd, code)
        # logging.debug("Command executed:\n%s", mask_sensitive_xml(xml_response))

        # Normalize socket bytes to UTF-8 str so live responses match dry-run string type
        return EppResultData(
            code=code,
            message=message,
            reason=reason,
            raw_response=(
                raw_response.decode("utf-8", errors="replace")
                if isinstance(raw_response, (bytes, bytearray))
                else raw_response
            ),
            client_transaction_id=client_transaction_id,
            server_transaction_id=server_transaction_id,
            repository_object_id=repository_object_id,
            result_data=None,
            parsed_xml=xml_response,
        )

    def execute(self, cmd: str) -> EppResultData:
        """
        Execute the command. Sending the request to the server and receive the response.

        :param str cmd: XML Command
        :return: Result object
        :rtype: EppResultData
        :raises EppCommunicatorException: When there is any errors.
        """
        try:
            if not self.greeting and not self._dry_run:
                raise EppCommunicatorException(
                    "The connection to the server has not been established yet!"
                )

            if self._dry_run:
                return self._execute_dry_run(cmd)

            expected_trid = self._extract_client_transaction_id(cmd)
            raw_response = self._execute_command(cmd)
            return self._parse_response(raw_response, expected_trid, cmd)
        except EppCommunicatorException as epp_ex:
            raise epp_ex
        except Exception as ex:
            raise EppCommunicatorException(ex) from ex

    def hello(self) -> bytes:
        """Send Hello command to the server and return greeting response."""
        logging.debug("Send Hello command to the server!")
        return self._execute_command(HELLO_XML)

    def login(
        self,
        user: str,
        password: str,
        extensions: Optional[list[str]] = None,
        new_password: Optional[str] = None,
    ) -> EppResultData:
        """
        Login the user to EPP server.

        :param user: username
        :param password: password
        :param extensions: A list of supported extension URIs
        :param new_password: RFC 5730 §2.9.1.1 password rotation. When provided,
            the server is asked to change the account password to this value as
            part of the login (<newPW> element). On success the new password
            becomes the cached credential for subsequent re-authentication.
            Note: <newPW> is optional in the base schema and server support for
            rotation is not universal. A server that does not implement it may
            reject the command or ignore <newPW> and authenticate with the old
            password — the protocol returns plain 1000 in both "applied" and
            "ignored" cases, so a mismatch only surfaces on a later login (2200).

        :return: Result object
        :rtype: EppResultData

        :raises EppCommunicatorException: When there are any errors.
        """
        if self._logged_in:
            raise EppCommunicatorException(
                "Already logged in to EPP server. Please logout before logging in again."
            )

        active_extensions = (
            getattr(self, "_extensions", []) if extensions is None else extensions
        )

        command_template = get_compiled_template(LOGIN_XML)
        command = command_template.render(
            user=user,
            password=password,
            extensions=active_extensions,
            new_password=new_password,
        )

        # Record whether the login request was actually handed to the
        # transport: if the connection was never established, execute()
        # raises before anything is sent, so the server definitely did not
        # see <newPW> and the "rotation state unknown" warning does not
        # apply (see below).
        request_sent = bool(self.greeting)

        try:
            result = self.execute(command)
        except Exception:
            # The server's verdict never arrived (timeout, connection drop,
            # malformed reply, ...). If a password rotation (<newPW>) was
            # requested AND the request reached the server, it may or may
            # not have been applied server-side before the reply was lost,
            # so the account password state is unknown: either the old or
            # the new password may be active. Note this warning is NOT
            # emitted on definite rejections (e.g. 2200) — a parsed error
            # response means the server did not apply the rotation and the
            # old password is still valid — nor when the request was never
            # sent at all (e.g. login() called before connect()).
            if new_password and request_sent:
                rotation_logger.warning(
                    "Login response was lost while a password rotation (<newPW>) "
                    "was pending: the server may or may not have applied it. If "
                    "the old password no longer works, authenticate with the new "
                    "password."
                )
            self._logged_in = False
            raise

        if result.code == EppResultCode.SUCCESS.value:
            self._logged_in = True
            self._user = user
            # When the server accepts a password rotation (<newPW>), the new
            # password is active on the server, so cache it for future
            # re-authentication (e.g. automatic re-login on context entry);
            # otherwise keep the supplied password.
            self._password = new_password if new_password else password
            self._extensions = active_extensions
            logging.info(
                "User %s logged in to %s:%s", self._user, self._server, self._port
            )
        elif result.code in (
            EppResultCode.AUTHENTICATION_ERROR.value,
            EppResultCode.AUTHENTICATION_ERROR_CLOSING_CONNECTION.value,
        ):
            # RFC 5730 §3: 2200 (Authentication error) and 2501 (Authentication error; server
            # closing connection) denote failed credentials validation on session authentication.
            self._logged_in = False
            reason_suffix = f" - Reason: {result.reason}" if result.reason else ""
            raise EppCommunicatorException(
                f"Incorrect user name or password. Please try again!{reason_suffix}"
            )
        else:
            self._logged_in = False
            raise EppCommunicatorException(
                f"Something went wrong! Code: {result.code} - Message: "
                f"{result.message} - Reason {result.reason}"
            )

        return result

    def disconnect(self) -> None:
        """Close and clean up socket connections without sending EPP commands."""
        self._logged_in = False
        if self._ssl_socket:
            try:
                self._ssl_socket.close()
            except Exception as exc:  # pylint: disable=broad-exception-caught
                logging.debug("Error closing SSL socket: %s", exc)
            self._ssl_socket = None

        if self._socket:
            try:
                self._socket.close()
            except Exception as exc:  # pylint: disable=broad-exception-caught
                logging.debug("Error closing socket: %s", exc)
            self._socket = None

        self.greeting = None

    def logout(self) -> EppResultData:
        """Logout the user from EPP server."""
        try:
            logout = self.execute(LOGOUT_XML)
            logging.info("User %s logged out from %s:%s", self._user, self._server, self._port)
            return logout
        finally:
            self._logged_in = False
            self.disconnect()
