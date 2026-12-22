"""
PyEpp command line interface module.
"""

# pylint: skip-file
import functools
import logging
import pprint
from types import SimpleNamespace

import click
from lxml import etree

from pyepp.epp import validate_new_password
from pyepp.helper import xml_pretty
from pyepp import (
    EppCommunicator,
    EppCommunicatorException,
    EppResultCode,
    EppResultData,
)
from pyepp.cli.utils import format_table, format_tsv


def _validate_raw_command(xml: bytes) -> str:
    """Validate the EPP envelope and return its message type."""
    parser = etree.XMLParser(
        resolve_entities=False, no_network=True, remove_comments=True, remove_pis=True
    )
    try:
        root = etree.fromstring(xml, parser)
    except etree.XMLSyntaxError as exc:
        raise click.UsageError("Expected a well-formed EPP command.") from exc

    namespace = "{urn:ietf:params:xml:ns:epp-1.0}"
    child = root[0] if len(root) == 1 else None
    if (
        root.getroottree().docinfo.doctype
        or root.tag != namespace + "epp"
        or child is None
        or (root.text or "").strip()
        or (child.tail or "").strip()
        or (child.text or "").strip()
        or any((item.tail or "").strip() for item in child)
        or not (
            (child.tag == namespace + "command" and len(child))
            or (child.tag == namespace + "hello" and not len(child))
            or (
                child.tag == namespace + "extension"
                and len(child)
                and all(
                    item.tag.startswith("{") and not item.tag.startswith(namespace)
                    for item in child
                )
            )
        )
    ):
        raise click.UsageError(
            "Expected an EPP command, hello, or extension containing elements from another namespace."
        )
    return etree.QName(child).localname


def login_logout(func):
    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        if self.dry_run:
            return func(self, *args, **kwargs)

        # In persistent session mode (e.g. interactive shell), reuse an already
        # connected and authenticated EPP session without logging out after each command.
        if getattr(self, "persistent_session", False):
            epp_client = getattr(self, "epp", None)
            if epp_client and epp_client.is_connected and epp_client.is_logged_in:
                # Guard command execution against interrupts (Ctrl+C / click.Abort) to prevent
                # leaving partially consumed response bytes on the wire that would poison future commands.
                try:
                    return func(self, *args, **kwargs)
                except (KeyboardInterrupt, click.Abort):
                    try:
                        self.disconnect()
                    except Exception as ex:
                        logging.debug("Disconnect failed on interrupt: %s", ex)
                    raise

            connected = False
            try:
                self.connect()
                connected = True
                self.login()
                return func(self, *args, **kwargs)
            except (KeyboardInterrupt, click.Abort):
                if connected:
                    try:
                        self.disconnect()
                    except Exception as ex:
                        logging.debug("Disconnect failed on interrupt: %s", ex)
                raise
            except BaseException:
                if connected:
                    try:
                        self.disconnect()
                    except Exception as ex:
                        logging.debug("Disconnect failed during cleanup: %s", ex)
                raise

        connected = False
        logged_in = False
        has_error = False
        try:
            self.connect()
            connected = True
            self.login()
            logged_in = True
            try:
                return func(self, *args, **kwargs)
            except BaseException:
                has_error = True
                raise
        except BaseException:
            has_error = True
            raise
        finally:
            if logged_in:
                try:
                    self.logout()
                except Exception as ex:
                    self.last_logout_error = ex
                    epp_client = getattr(self, "epp", None)
                    if epp_client is not None and hasattr(epp_client, "_last_logout_error"):
                        epp_client._last_logout_error = ex  # pylint: disable=protected-access
                    if not has_error:
                        logging.warning("Logout failed during cleanup: %s", ex)
                    else:
                        logging.debug("Logout failed during cleanup: %s", ex)
            elif connected:
                try:
                    self.disconnect()
                except Exception as ex:
                    if not has_error:
                        logging.warning("Disconnect failed during cleanup: %s", ex)
                    else:
                        logging.debug("Disconnect failed during cleanup: %s", ex)

    return wrapper


class PyEppCli:
    def __init__(
        self,
        server,
        port,
        client_cert,
        client_key,
        user,
        password,
        extensions,
        output_format,
        no_pretty,
        dry_run=False,
        profile_name=None,
        config_file=None,
        persistent_session=False,
        debug=False,
        verbose=False,
        timeout=None,
        new_password=None,
        prompt_new_password=False,
    ):
        self.epp = EppCommunicator(
            server, port, client_cert, client_key, dry_run, timeout=timeout
        )

        self.user = user
        self.password = password
        self.new_password = new_password
        self.prompt_new_password = prompt_new_password

        self.extensions = extensions

        self.output_format = output_format.upper() if output_format else "XML"
        self.no_pretty = no_pretty
        self.dry_run = dry_run
        self.profile_name = profile_name
        self.config_file = config_file
        self.persistent_session = persistent_session
        self.debug = debug
        self.verbose = verbose

        self.registry_object = None
        self.last_result = None
        self.last_latency_ms = None
        self.poll_queue_count = None
        self.last_logout_error = None
        self.session_history = []

    def connect(self):
        if self.epp.rotation_uncertain:
            raise EppCommunicatorException(
                "Password rotation outcome unknown. Verify the active password, then "
                "reload the updated profile with 'use <profile>' or restart the shell."
            )
        # Collect the secret before starting the registry's login timeout.
        if self.prompt_new_password and not self.dry_run:
            password = click.prompt(
                "New password", hide_input=True, confirmation_prompt=True, err=True
            )
            try:
                validate_new_password(password)
            except ValueError as exc:
                raise click.ClickException(str(exc)) from exc
            self.new_password = password
            self.prompt_new_password = False
        self.epp.connect()

    def disconnect(self):
        self.epp.disconnect()

    def login(self):
        try:
            self.epp.login(
                self.user,
                self.password,
                new_password=self.new_password,
                extensions=self.extensions,
            )
        except BaseException:
            # Never replay a rotation that may have already taken effect.
            if self.epp.rotation_uncertain is True:
                self.new_password = None
            raise
        # Consume the rotation once so reconnects use only the updated password.
        if self.new_password:
            self.password = self.epp._password or self.new_password
            self.new_password = None
            click.echo(
                "Password rotation (<newPW>) was requested with this login and "
                "the server accepted the login. If the server enforced <newPW>, "
                "the new password is now active: update your stored password "
                "(e.g. the matching profile in your config.ini) so later logins "
                "use it. Note that some servers ignore <newPW> and still return "
                "success, so this is only confirmed definitively at your next "
                "login.",
                err=True,
            )

    def logout(self):
        """Cleanly log out of the EPP server, validating the result code.

        Raises:
            EppCommunicatorException: If the server returns a non-success response code.
        """
        res = self.epp.logout()
        code = getattr(res, "code", None)
        if isinstance(code, int) and code not in (
            EppResultCode.SUCCESS_END_SESSION.value,
            EppResultCode.SUCCESS.value,
        ):
            reason = f" - {res.reason}" if getattr(res, "reason", None) else ""
            msg = getattr(res, "message", "Command failed")
            raise EppCommunicatorException(f"Logout failed with code {code}: {msg}{reason}")
        return res

    def hello(self):
        if self.dry_run:
            return self.epp.hello()

        # In a persistent session, reuse the open socket if already connected and
        # authenticated so that the active session is not torn down.
        if (
            getattr(self, "persistent_session", False)
            and self.epp.is_connected
            and self.epp.is_logged_in
        ):
            try:
                return self.epp.hello()
            except (KeyboardInterrupt, click.Abort):
                try:
                    self.disconnect()
                except Exception as ex:
                    logging.debug("Disconnect failed on interrupt: %s", ex)
                raise

        connected = False
        try:
            self.epp.connect()
            connected = True
            return self.epp.hello()
        finally:
            # Always disconnect temporary unauthenticated connections opened solely for hello
            if connected and not getattr(self.epp, "is_logged_in", False):
                try:
                    self.disconnect()
                except Exception as ex:
                    logging.debug("Disconnect failed during hello cleanup: %s", ex)

    def format_output(self, result: EppResultData):
        self.last_result = result
        fmt = self.output_format.upper() if self.output_format else "XML"
        if fmt == "XML":
            output = getattr(result, "raw_response", result)
            if not self.no_pretty and output:
                output = xml_pretty(output)
        elif fmt == "MIN":
            output = getattr(result, "result_data", result)
            if not self.no_pretty and output is not None:
                output = pprint.pformat(output)
        elif fmt == "TABLE":
            # TABLE format: Displays all EppResultData fields except raw_response and parsed_xml.
            # When --no-pretty is supplied, plain tab-separated (TSV) format is emitted.
            # If the response is not an EppResultData instance (e.g. raw greeting or unexpected response),
            # or if table generation encounters an unexpected error, safely fall back to XML output.
            if isinstance(result, EppResultData) and not result.dry_run:
                try:
                    if self.no_pretty:
                        output = format_tsv(result)
                    else:
                        output = format_table(result)

                    if output is None:
                        # Fallback to XML when response payload cannot be represented in tabular form
                        output = getattr(result, "raw_response", result)
                        if not self.no_pretty and output:
                            output = xml_pretty(output)
                except Exception:  # pylint: disable=broad-exception-caught
                    # Fallback to XML when table formatting encounters an unexpected failure
                    output = getattr(result, "raw_response", result)
                    if not self.no_pretty and output:
                        output = xml_pretty(output)
            else:
                # Fallback to XML when result is not an EppResultData instance
                output = getattr(result, "raw_response", result)
                if not self.no_pretty and output:
                    output = xml_pretty(output)
        else:
            output = result
            if not self.no_pretty:
                output = pprint.pformat(output)

        return output

    def execute(self, cmd: str):
        # A hello returns a greeting without a login or command result.
        if not self.dry_run and _validate_raw_command(cmd.encode("utf-8")) == "hello":
            if self.new_password or self.prompt_new_password:
                option = "--prompt-new-password" if self.prompt_new_password else "--new-password"
                click.echo(f"Warning: <hello/> does not authenticate, so {option} has no effect.", err=True)
            return self.hello()
        return self._execute_raw(cmd)

    @login_logout
    def _execute_raw(self, cmd: str):
        result = self.epp.execute(cmd)
        # Never carry simulated raw login credentials into a live shell session.
        if not result.dry_run and getattr(self.epp, "is_logged_in", False):
            if getattr(self.epp, "_user", None) is not None:
                self.user = self.epp._user
            if getattr(self.epp, "_password", None) is not None:
                self.password = self.epp._password
            if getattr(self.epp, "_extensions", None) is not None:
                self.extensions = (
                    tuple(self.epp._extensions) if self.epp._extensions else None
                )
        return self.format_output(result)

    @property
    def command_transport(self):
        """Authenticate only after the registry command has validated and rendered its XML."""
        return SimpleNamespace(execute=self._execute_xml)

    @login_logout
    def _execute_xml(self, command):
        return self.epp.execute(command)

    def check(self, *args, **kwargs):
        result = self.registry_object.check(*args, **kwargs)
        return self.format_output(result)

    def info(self, *args, **kwargs):
        result = self.registry_object.info(*args, **kwargs)
        return self.format_output(result)

    def delete(self, *args, **kwargs):
        result = self.registry_object.delete(*args, **kwargs)
        return self.format_output(result)

    def update(self, *args, **kwargs):
        result = self.registry_object.update(*args, **kwargs)
        return self.format_output(result)

    def create(self, *args, **kwargs):
        result = self.registry_object.create(*args, **kwargs)
        return self.format_output(result)

    def renew(self, *args, **kwargs):
        result = self.registry_object.renew(*args, **kwargs)
        return self.format_output(result)

    def transfer(self, *args, **kwargs):
        result = self.registry_object.transfer(*args, **kwargs)
        return self.format_output(result)

    def _update_poll_queue_count(self, result):
        """Update cached poll queue count from a Poll request/acknowledge result."""
        if not isinstance(result, EppResultData) or result.dry_run:
            return
        data = getattr(result, "result_data", None)
        if data is not None and hasattr(data, "message_count"):
            try:
                self.poll_queue_count = int(data.message_count)
            except (TypeError, ValueError):
                pass
        elif str(getattr(result, "code", "")) == "1300":
            # RFC 5730 code 1300: Command completed successfully; no messages
            self.poll_queue_count = 0

    def request(self, *args, **kwargs):
        result = self.registry_object.request(*args, **kwargs)
        self._update_poll_queue_count(result)
        return self.format_output(result)

    def acknowledge(self, *args, **kwargs):
        result = self.registry_object.acknowledge(*args, **kwargs)
        self._update_poll_queue_count(result)
        return self.format_output(result)

    def restore(self, *args, **kwargs):
        result = self.registry_object.restore(*args, **kwargs)
        return self.format_output(result)

    def restore_report(self, *args, **kwargs):
        result = self.registry_object.restore_report(*args, **kwargs)
        return self.format_output(result)


pass_pyepp_cli = click.make_pass_decorator(PyEppCli)
