"""
CLI base module and decorator unit tests.
"""
import logging
import os
import pprint
import re
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import click
from click.testing import CliRunner

from pyepp import (
    EppResultData,
    DomainData,
    ContactData,
    PostalInfoData,
    AddressData,
    DSRecordData,
    DigestTypeEnum,
    DNSSECAlgorithm,
)
from pyepp.host import HostData, IPAddressData
from pyepp.cli.cli import PyEppCli, _validate_raw_command, login_logout
from pyepp.cli.utils import format_table, format_tsv
from pyepp.cli.__main__ import pyepp_cli, load_config, CONTEXT_SETTINGS
from pyepp.epp import EppCommunicator, EppCommunicatorException
from pyepp.profiles import _clear_warned_permission_paths


class _DynamicStderrHandler(logging.StreamHandler):
    """StreamHandler that resolves sys.stderr at emit time.

    A StreamHandler created at import time keeps a reference to the sys.stderr
    that existed at that moment, bypassing CliRunner's per-invocation capture
    buffer. This handler instead writes to whatever sys.stderr is active when
    the record is emitted, so log records emitted during a CLI invocation are
    captured into result.stderr exactly like a real process stderr handler.
    """

    @property
    def stream(self):
        return sys.stderr

    @stream.setter
    def stream(self, value):
        # Intentionally ignored: the stream is resolved dynamically at emit.
        pass


class DummyCli:
    """Dummy CLI class to test the login_logout decorator."""

    def __init__(self, dry_run=False, persistent_session=False):
        self.dry_run = dry_run
        self.persistent_session = persistent_session
        self.connect = MagicMock()
        self.disconnect = MagicMock()
        self.login = MagicMock()
        self.logout = MagicMock()
        self.last_logout_error = None
        self.epp = MagicMock()
        self.epp.is_connected = False
        self.epp.is_logged_in = False
        self.epp._last_logout_error = None

    @login_logout
    def execute_command(self, *args, **kwargs):
        """Dummy command method."""
        return "command_result"


class CliDecoratorTest(unittest.TestCase):
    """
    Test suite for the login_logout decorator and its edge cases.
    """

    def test_login_logout_success(self) -> None:
        """Verify normal execution connects, logs in, executes, and logs out."""
        cli = DummyCli(dry_run=False)
        order = []
        cli.connect.side_effect = lambda: order.append("connect")
        cli.login.side_effect = lambda: order.append("login")
        cli.logout.side_effect = lambda: order.append("logout")

        result = cli.execute_command("arg1", key="val")

        self.assertEqual(result, "command_result")
        self.assertEqual(order, ["connect", "login", "logout"])
        cli.connect.assert_called_once()
        cli.login.assert_called_once()
        cli.logout.assert_called_once()
        cli.disconnect.assert_not_called()

    def test_login_logout_func_raises_exception(self) -> None:
        """Verify logout is still invoked when the decorated function raises an exception."""
        cli = DummyCli(dry_run=False)

        class FailingCli(DummyCli):
            @login_logout
            def execute_command(self, *args, **kwargs):
                raise EppCommunicatorException("EPP Command failed")

        failing_cli = FailingCli(dry_run=False)

        with self.assertRaises(EppCommunicatorException) as context:
            failing_cli.execute_command()

        self.assertEqual(str(context.exception), "EPP Command failed")
        failing_cli.connect.assert_called_once()
        failing_cli.login.assert_called_once()
        failing_cli.logout.assert_called_once()
        failing_cli.disconnect.assert_not_called()

    def test_login_logout_dry_run_success(self) -> None:
        """Verify connect, login, and logout are skipped in dry-run mode."""
        cli = DummyCli(dry_run=True)

        result = cli.execute_command()

        self.assertEqual(result, "command_result")
        cli.connect.assert_not_called()
        cli.login.assert_not_called()
        cli.logout.assert_not_called()
        cli.disconnect.assert_not_called()

    def test_login_logout_dry_run_exception(self) -> None:
        """Verify logout is skipped in dry-run mode even when an exception is raised."""
        class FailingCli(DummyCli):
            @login_logout
            def execute_command(self, *args, **kwargs):
                raise ValueError("Dry run error")

        failing_cli = FailingCli(dry_run=True)

        with self.assertRaises(ValueError) as context:
            failing_cli.execute_command()

        self.assertEqual(str(context.exception), "Dry run error")
        failing_cli.connect.assert_not_called()
        failing_cli.login.assert_not_called()
        failing_cli.logout.assert_not_called()
        failing_cli.disconnect.assert_not_called()

    def test_login_logout_cleanup_logout_exception_on_func_error(self) -> None:
        """Verify that a logout error during cleanup does not mask the original exception."""
        class FailingCli(DummyCli):
            @login_logout
            def execute_command(self, *args, **kwargs):
                raise EppCommunicatorException("Original command failure")

        failing_cli = FailingCli(dry_run=False)
        failing_cli.logout.side_effect = RuntimeError("Network error during logout")

        with self.assertLogs(level=logging.DEBUG) as log_capture:
            with self.assertRaises(EppCommunicatorException) as context:
                failing_cli.execute_command()

        self.assertEqual(str(context.exception), "Original command failure")
        failing_cli.logout.assert_called_once()
        self.assertTrue(
            any("Logout failed during cleanup: Network error during logout" in msg
                for msg in log_capture.output)
        )

    def test_login_logout_cleanup_logout_exception_on_func_success(self) -> None:
        """Verify that a logout error during cleanup is suppressed and command result returned."""
        cli = DummyCli(dry_run=False)
        cli.logout.side_effect = RuntimeError("Network error during logout")

        with self.assertLogs(level=logging.DEBUG) as log_capture:
            result = cli.execute_command()

        self.assertEqual(result, "command_result")
        cli.logout.assert_called_once()
        self.assertTrue(
            any("Logout failed during cleanup: Network error during logout" in msg
                for msg in log_capture.output)
        )

    def test_login_logout_connect_fails(self) -> None:
        """Verify that if connect fails, logout and disconnect are not called and exception propagates."""
        cli = DummyCli(dry_run=False)
        cli.connect.side_effect = EppCommunicatorException("Connection failed")

        with self.assertRaises(EppCommunicatorException) as context:
            cli.execute_command()

        self.assertEqual(str(context.exception), "Connection failed")
        cli.connect.assert_called_once()
        cli.login.assert_not_called()
        cli.logout.assert_not_called()
        cli.disconnect.assert_not_called()

    def test_login_logout_login_fails(self) -> None:
        """Verify that if login fails after connect, disconnect is called and logout is not called."""
        cli = DummyCli(dry_run=False)
        cli.login.side_effect = EppCommunicatorException("Authentication failed")

        with self.assertRaises(EppCommunicatorException) as context:
            cli.execute_command()

        self.assertEqual(str(context.exception), "Authentication failed")
        cli.connect.assert_called_once()
        cli.login.assert_called_once()
        cli.disconnect.assert_called_once()
        cli.logout.assert_not_called()

    def test_login_logout_cleanup_disconnect_exception_on_login_fails(self) -> None:
        """Verify that a disconnect error during cleanup does not mask the login exception."""
        cli = DummyCli(dry_run=False)
        cli.login.side_effect = EppCommunicatorException("Authentication failed")
        cli.disconnect.side_effect = RuntimeError("Socket error during disconnect")

        with self.assertLogs(level=logging.DEBUG) as log_capture:
            with self.assertRaises(EppCommunicatorException) as context:
                cli.execute_command()

        self.assertEqual(str(context.exception), "Authentication failed")
        cli.connect.assert_called_once()
        cli.login.assert_called_once()
        cli.disconnect.assert_called_once()
        cli.logout.assert_not_called()
        self.assertTrue(
            any("Disconnect failed during cleanup: Socket error during disconnect" in msg
                for msg in log_capture.output)
        )

    def test_login_logout_persistent_session_active_interrupt_disconnects(self) -> None:
        """Verify that KeyboardInterrupt or click.Abort in an active persistent session disconnects before raising."""
        class InterruptedCli(DummyCli):
            @login_logout
            def execute_command(self, *args, **kwargs):
                raise KeyboardInterrupt()

        interrupted_cli = InterruptedCli(persistent_session=True)
        interrupted_cli.epp.is_connected = True
        interrupted_cli.epp.is_logged_in = True

        with self.assertRaises(KeyboardInterrupt):
            interrupted_cli.execute_command()

        interrupted_cli.disconnect.assert_called_once()

        class AbortedCli(DummyCli):
            @login_logout
            def execute_command(self, *args, **kwargs):
                raise click.Abort()

        aborted_cli = AbortedCli(persistent_session=True)
        aborted_cli.epp.is_connected = True
        aborted_cli.epp.is_logged_in = True

        with self.assertRaises(click.Abort):
            aborted_cli.execute_command()

        aborted_cli.disconnect.assert_called_once()

    def test_login_logout_persistent_session_reconnect_interrupt_disconnects(self) -> None:
        """Verify that an interrupt during reconnect in a persistent session disconnects the socket."""
        class InterruptedReconnectCli(DummyCli):
            @login_logout
            def execute_command(self, *args, **kwargs):
                raise click.Abort()

        cli = InterruptedReconnectCli(persistent_session=True)
        cli.epp.is_connected = False
        cli.epp.is_logged_in = False

        with self.assertRaises(click.Abort):
            cli.execute_command()

        cli.connect.assert_called_once()
        cli.login.assert_called_once()
        cli.disconnect.assert_called_once()

    def test_login_logout_cleanup_records_last_logout_error_and_warns(self) -> None:
        """Verify that logout failures during normal cleanup set last_logout_error and log a warning."""
        cli = DummyCli(dry_run=False)
        cli.logout.side_effect = RuntimeError("Logout timeout")

        with self.assertLogs(level=logging.WARNING) as log_capture:
            result = cli.execute_command()

        self.assertEqual(result, "command_result")
        self.assertIsInstance(cli.last_logout_error, RuntimeError)
        self.assertIsInstance(cli.epp._last_logout_error, RuntimeError)
        self.assertTrue(
            any("Logout failed during cleanup: Logout timeout" in msg for msg in log_capture.output)
        )


class PyEppCliSessionTest(unittest.TestCase):
    """Test suite for PyEppCli session management, logout validation, and hello."""

    def test_pyepp_cli_logout_validates_result_code(self) -> None:
        """Verify logout accepts codes 1500 and 1000, and raises on non-success codes."""
        cli = PyEppCli(
            "localhost", "700", None, None, "user", "pass", [], output_format="XML", no_pretty=False
        )
        mock_epp = MagicMock()
        cli.epp = mock_epp

        # Code 1500 (SUCCESS_END_SESSION)
        res_1500 = EppResultData(
            code=1500,
            message="Command completed successfully; ending session",
            raw_response="<epp/>",
            result_data={},
        )
        mock_epp.logout.return_value = res_1500
        self.assertEqual(cli.logout(), res_1500)

        # Code 1000 (SUCCESS)
        res_1000 = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<epp/>",
            result_data={},
        )
        mock_epp.logout.return_value = res_1000
        self.assertEqual(cli.logout(), res_1000)

        # Code 2000 (Unknown command or failure)
        res_2000 = EppResultData(
            code=2000,
            message="Command syntax error",
            reason="Invalid tag",
            raw_response="<epp/>",
            result_data={},
        )
        mock_epp.logout.return_value = res_2000
        with self.assertRaises(EppCommunicatorException) as ctx:
            cli.logout()
        self.assertIn("Logout failed with code 2000", str(ctx.exception))
        self.assertIn("Command syntax error - Invalid tag", str(ctx.exception))

    def test_pyepp_cli_hello_interrupt_disconnects(self) -> None:
        """Verify hello() disconnects on KeyboardInterrupt or click.Abort in persistent session."""
        cli = PyEppCli(
            "localhost", "700", None, None, "user", "pass", [], output_format="XML", no_pretty=False
        )
        cli.persistent_session = True
        mock_epp = MagicMock()
        mock_epp.is_connected = True
        mock_epp.is_logged_in = True
        cli.epp = mock_epp

        mock_epp.hello.side_effect = KeyboardInterrupt()
        with patch.object(cli, "disconnect") as mock_disc:
            with self.assertRaises(KeyboardInterrupt):
                cli.hello()
            mock_disc.assert_called_once()

        mock_epp.hello.side_effect = click.Abort()
        with patch.object(cli, "disconnect") as mock_disc:
            with self.assertRaises(click.Abort):
                cli.hello()
            mock_disc.assert_called_once()

    def test_pyepp_cli_login_passes_new_password_and_syncs_on_success(self) -> None:
        """Verify login() forwards new_password and syncs/clears it after a successful rotation."""
        cli = PyEppCli(
            "localhost", "700", None, None, "user", "pass", [],
            output_format="XML", no_pretty=False, new_password="NewSecret1!",
        )
        mock_epp = MagicMock()
        # EppCommunicator.login() caches the rotated password on success.
        mock_epp._password = "NewSecret1!"
        cli.epp = mock_epp

        cli.login()

        mock_epp.login.assert_called_once_with(
            "user", "pass", new_password="NewSecret1!", extensions=[]
        )
        self.assertEqual(cli.password, "NewSecret1!")
        self.assertIsNone(cli.new_password)

    def test_pyepp_cli_login_without_new_password_forwards_none(self) -> None:
        """Verify login() forwards new_password=None when no rotation is pending."""
        cli = PyEppCli(
            "localhost", "700", None, None, "user", "pass", [],
            output_format="XML", no_pretty=False,
        )
        mock_epp = MagicMock()
        cli.epp = mock_epp

        cli.login()

        mock_epp.login.assert_called_once_with(
            "user", "pass", new_password=None, extensions=[]
        )
        self.assertEqual(cli.password, "pass")

    def test_pyepp_cli_login_failure_preserves_credentials_and_rotation(self) -> None:
        """Verify a failed login leaves CLI credentials and the pending rotation untouched."""
        cli = PyEppCli(
            "localhost", "700", None, None, "user", "pass", [],
            output_format="XML", no_pretty=False, new_password="NewSecret1!",
        )
        mock_epp = MagicMock()
        mock_epp.login.side_effect = EppCommunicatorException(
            "Incorrect user name or password."
        )
        cli.epp = mock_epp

        with self.assertRaises(EppCommunicatorException):
            cli.login()

        self.assertEqual(cli.password, "pass")
        self.assertEqual(cli.new_password, "NewSecret1!")

    def test_pyepp_cli_login_rotation_confirmation_on_stderr(self) -> None:
        """Verify a successful <newPW> login confirms rotation on stderr without printing the password."""
        cli = PyEppCli(
            "localhost", "700", None, None, "user", "pass", [],
            output_format="XML", no_pretty=False, new_password="NewSecret1!",
        )
        mock_epp = MagicMock()
        # EppCommunicator.login() caches the rotated password on success.
        mock_epp._password = "NewSecret1!"
        cli.epp = mock_epp

        with patch("click.echo") as mock_echo:
            cli.login()

        # Exactly one confirmation, routed to stderr so stdout stays parseable
        mock_echo.assert_called_once()
        args, kwargs = mock_echo.call_args
        message = str(args[0]) if args else str(kwargs.get("message", ""))
        self.assertTrue(kwargs.get("err", False))
        self.assertIn("rotation", message.lower())
        # Remind the user to update the stored password, and never print it
        self.assertIn("config.ini", message)
        self.assertNotIn("NewSecret1!", message)
        # The password is synced CLI-side but must not leak into the message
        self.assertEqual(cli.password, "NewSecret1!")


class CliFormatOutputTest(unittest.TestCase):
    """
    Test suite for PyEppCli.format_output and MIN output formatting.
    """

    def setUp(self) -> None:
        self.cli_min = PyEppCli(
            "localhost",
            "700",
            None,
            None,
            "user",
            "pass",
            [],
            output_format="MIN",
            no_pretty=False,
        )
        self.cli_min_raw = PyEppCli(
            "localhost",
            "700",
            None,
            None,
            "user",
            "pass",
            [],
            output_format="MIN",
            no_pretty=True,
        )
        self.cli_table = PyEppCli(
            "localhost",
            "700",
            None,
            None,
            "user",
            "pass",
            [],
            output_format="TABLE",
            no_pretty=False,
        )
        self.cli_table_raw = PyEppCli(
            "localhost",
            "700",
            None,
            None,
            "user",
            "pass",
            [],
            output_format="TABLE",
            no_pretty=True,
        )

    def test_min_format_pretty_dict(self) -> None:
        """Verify MIN output format pretty-prints dictionary result_data with pprint."""
        check_data = {
            "example1.nz": {"avail": False, "reason": "Registered"},
            "example2.nz": {"avail": True, "reason": None},
        }
        result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<raw/>",
            result_data=check_data,
        )
        output = self.cli_min.format_output(result)
        self.assertIsInstance(output, str)
        self.assertEqual(output, pprint.pformat(check_data))
        self.assertIn("\n", output)

    def test_min_format_pretty_dataclass(self) -> None:
        """Verify MIN output format pretty-prints dataclass result_data with pprint."""
        domain_data = DomainData(
            domain_name="example.nz",
            registrant="reg-1",
            admin="adm-1",
            status=["ok"],
            host=["ns1.example.nz"],
        )
        result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<raw/>",
            result_data=domain_data,
        )
        output = self.cli_min.format_output(result)
        self.assertIsInstance(output, str)
        self.assertEqual(output, pprint.pformat(domain_data))
        self.assertIn("\n", output)
        self.assertIn("DomainData(", output)
        self.assertIn("domain_name='example.nz'", output)

    def test_min_format_none_result_data(self) -> None:
        """Verify MIN output format returns None when result_data is None."""
        result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<raw/>",
            result_data=None,
        )
        output = self.cli_min.format_output(result)
        self.assertIsNone(output)

    def test_min_format_no_pretty(self) -> None:
        """Verify MIN output format returns raw result_data when no_pretty is True."""
        check_data = {"example.nz": {"avail": True, "reason": None}}
        result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<raw/>",
            result_data=check_data,
        )
        output = self.cli_min_raw.format_output(result)
        self.assertEqual(output, check_data)

    def test_output_format_case_insensitivity(self) -> None:
        """Verify output_format lowercase 'min' is normalized and formatted."""
        cli = PyEppCli(
            "localhost",
            "700",
            None,
            None,
            "user",
            "pass",
            [],
            output_format="min",
            no_pretty=False,
        )
        self.assertEqual(cli.output_format, "MIN")
        result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<raw/>",
            result_data={"test.nz": {"avail": True, "reason": None}},
        )
        output = cli.format_output(result)
        self.assertEqual(
            output, pprint.pformat({"test.nz": {"avail": True, "reason": None}})
        )

    def test_cli_runner_min_flags_and_output(self) -> None:
        """Verify CLI runner accepts -o min, --output-format min and displays pretty result_data."""
        runner = CliRunner()
        check_data = {
            "domain1.nz": {"avail": False, "reason": "Registered"},
            "domain2.nz": {"avail": True, "reason": None},
        }
        mock_result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<raw/>",
            result_data=check_data,
        )

        for flag in ["-o", "--output-format"]:
            with patch("pyepp.domain.Domain.check", return_value=mock_result):
                result = runner.invoke(
                    pyepp_cli,
                    [
                        "--server",
                        "localhost",
                        "--port",
                        "700",
                        "--user",
                        "user",
                        "--password",
                        "pass",
                        flag,
                        "min",
                        "--dry-run",
                        "domain",
                        "check",
                        "domain1.nz",
                        "domain2.nz",
                    ],
                )
                self.assertEqual(result.exit_code, 0)
                expected_pretty = pprint.pformat(check_data)
                self.assertIn(expected_pretty, result.output)

    def test_cli_runner_min_no_pretty(self) -> None:
        """Verify CLI runner with --no-pretty outputs raw single-line dictionary."""
        runner = CliRunner()
        check_data = {
            "domain1.nz": {"avail": False, "reason": "Registered"},
            "domain2.nz": {"avail": True, "reason": None},
        }
        mock_result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<raw/>",
            result_data=check_data,
        )

        with patch("pyepp.domain.Domain.check", return_value=mock_result):
            result = runner.invoke(
                pyepp_cli,
                [
                    "--server",
                    "localhost",
                    "--port",
                    "700",
                    "--user",
                    "user",
                    "--password",
                    "pass",
                    "-o",
                    "min",
                    "--no-pretty",
                    "--dry-run",
                    "domain",
                    "check",
                    "domain1.nz",
                    "domain2.nz",
                ],
            )
            self.assertEqual(result.exit_code, 0)
            self.assertIn(str(check_data), result.output)

    def test_cli_runner_min_file_output(self) -> None:
        """Verify CLI runner with -f / --file writes MIN pretty output to file successfully."""
        runner = CliRunner()
        domain_data = DomainData(
            domain_name="example.nz",
            registrant="reg-1",
            status=["ok"],
        )
        mock_result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<raw/>",
            result_data=domain_data,
        )

        with tempfile.NamedTemporaryFile(delete=False) as tf:
            out_path = tf.name

        try:
            with patch("pyepp.domain.Domain.info", return_value=mock_result):
                result = runner.invoke(
                    pyepp_cli,
                    [
                        "--server",
                        "localhost",
                        "--port",
                        "700",
                        "--user",
                        "user",
                        "--password",
                        "pass",
                        "--output-format",
                        "min",
                        "-f",
                        out_path,
                        "--dry-run",
                        "domain",
                        "info",
                        "example.nz",
                    ],
                )
                self.assertEqual(result.exit_code, 0)
                with open(out_path, "r", encoding="utf-8") as f:
                    file_content = f.read()
                self.assertIn("DomainData(", file_content)
                self.assertIn("domain_name='example.nz'", file_content)
                self.assertIn("\n", file_content)
        finally:
            if os.path.exists(out_path):
                os.remove(out_path)

    def test_table_format_pretty_dict(self) -> None:
        """Verify TABLE output format renders Master EPP Response table and Check Results sub-table."""
        check_data = {
            "example1.nz": {"avail": False, "reason": "Registered"},
            "example2.nz": {"avail": True, "reason": None},
        }
        result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<raw_xml_payload/>",
            result_data=check_data,
            client_transaction_id="cl-trid-123",
            server_transaction_id="sv-trid-456",
        )
        output = self.cli_table.format_output(result)
        self.assertIsInstance(output, str)
        # Master envelope section
        self.assertIn("[ EPP Response ]", output)
        self.assertIn("| Field", output)
        self.assertIn("| Value", output)
        self.assertIn("1000", output)
        self.assertIn("Command completed successfully", output)
        self.assertIn("cl-trid-123", output)
        self.assertIn("sv-trid-456", output)
        # Dedicated check sub-table section
        self.assertIn("[ Check Results ]", output)
        self.assertIn("| Entity", output)
        self.assertIn("| Available", output)
        self.assertIn("| Reason", output)
        self.assertIn("example1.nz", output)
        self.assertIn("No", output)
        self.assertIn("Registered", output)
        self.assertIn("example2.nz", output)
        self.assertIn("Yes", output)
        # raw_response and parsed_xml must be strictly omitted
        self.assertNotIn("raw_response", output)
        self.assertNotIn("<raw_xml_payload/>", output)
        self.assertNotIn("parsed_xml", output)

    def test_table_format_pretty_dataclass(self) -> None:
        """Verify TABLE output format renders Master EPP table and Domain Information sub-table."""
        domain_data = DomainData(
            domain_name="example.nz",
            registrant="reg-1",
            admin="adm-1",
            status=["ok"],
            host=["ns1.example.nz"],
        )
        result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<raw/>",
            result_data=domain_data,
        )
        output = self.cli_table.format_output(result)
        self.assertIn("[ EPP Response ]", output)
        self.assertIn("[ Domain Information: example.nz ]", output)
        # Verify table titles are ANSI-colorized (cyan + bold)
        self.assertIn("\x1b[36m", output)
        self.assertIn("| Property", output)
        self.assertIn("| Value", output)
        self.assertIn("domain_name", output)
        self.assertIn("example.nz", output)
        self.assertIn("registrant", output)
        self.assertIn("reg-1", output)
        self.assertIn("nameservers", output)
        self.assertIn("ns1.example.nz", output)
        self.assertNotIn("raw_response", output)

    def test_table_format_contact_data(self) -> None:
        """Verify TABLE output format renders Contact Information sub-table with postal details."""
        postal = PostalInfoData(
            name="John Doe",
            organization="ACME Corp",
            address=AddressData(
                street_1="123 Main St",
                street_2="Suite 400",
                city="Wellington",
                country_code="NZ",
            ),
        )
        contact = ContactData(
            id="sh8013",
            email="jdoe@example.nz",
            postal_info=postal,
            phone="+64.41234567",
            status=["ok"],
            privacy=["email"],
        )
        result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<raw/>",
            result_data=contact,
        )
        output = self.cli_table.format_output(result)
        self.assertIn("[ EPP Response ]", output)
        self.assertIn("[ Contact Information: sh8013 ]", output)
        self.assertIn("jdoe@example.nz", output)
        self.assertIn("John Doe", output)
        self.assertIn("ACME Corp", output)
        self.assertIn("123 Main St", output)
        self.assertIn("+64.41234567", output)
        self.assertIn("email", output)
        self.assertIn("ok", output)

    def test_table_format_host_data(self) -> None:
        """Verify TABLE output format renders Host Information sub-table with IP addresses."""
        host_data = HostData(
            host_name="ns1.example.nz",
            address=[
                IPAddressData(address="192.0.2.1", ip="v4"),
                IPAddressData(address="2001:db8::1", ip="v6"),
            ],
            status=["ok"],
        )
        result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<raw/>",
            result_data=host_data,
        )
        output = self.cli_table.format_output(result)
        self.assertIn("[ EPP Response ]", output)
        self.assertIn("[ Host Information: ns1.example.nz ]", output)
        self.assertIn("192.0.2.1 (v4)", output)
        self.assertIn("2001:db8::1 (v6)", output)
        self.assertIn("ok", output)

    def test_table_and_tsv_format_dnssec_ds_records(self) -> None:
        """Verify TABLE and TSV representations include DS digest_type for enum and string values."""
        # Record with enum values
        ds_enum = DSRecordData(
            key_tag=12345,
            algorithm=DNSSECAlgorithm.RSA_SHA_256,
            digest_type=DigestTypeEnum.SHA_256,
            digest="49FD46E6C4B45C55D4AC49DA1B7728F6",
        )
        # Record with parsed string values (as returned by Domain.info())
        ds_str = DSRecordData(
            key_tag="54321",
            algorithm="8",
            digest_type="2",
            digest="ABCDEF0123456789ABCDEF0123456789",
        )
        domain_data = DomainData(
            domain_name="example.nz",
            dns_sec=[ds_enum, ds_str],
        )
        result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<raw/>",
            result_data=domain_data,
        )

        # 1. TABLE format output
        table_output = self.cli_table.format_output(result)
        self.assertIn("KeyTag: 12345", table_output)
        self.assertIn("Alg: RSA_SHA_256", table_output)
        self.assertIn("DigestType: SHA_256", table_output)
        self.assertIn("49FD46E6C4B45C55D4AC49DA1B7728F6", table_output)
        self.assertIn("KeyTag: 54321", table_output)
        self.assertIn("Alg: 8", table_output)
        self.assertIn("DigestType: 2", table_output)
        self.assertIn("ABCDEF0123456789ABCDEF0123456789", table_output)

        # 2. TSV format output
        tsv_output = self.cli_table_raw.format_output(result)
        self.assertIn("KeyTag: 12345", tsv_output)
        self.assertIn("Alg: RSA_SHA_256", tsv_output)
        self.assertIn("DigestType: SHA_256", tsv_output)
        self.assertIn("KeyTag: 54321", tsv_output)
        self.assertIn("Alg: 8", tsv_output)
        self.assertIn("DigestType: 2", tsv_output)

    def test_table_format_none_result_data(self) -> None:
        """Verify TABLE output format renders only Master EPP table when result_data is None."""
        result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<raw/>",
            result_data=None,
        )
        output = self.cli_table.format_output(result)
        self.assertIn("[ EPP Response ]", output)
        self.assertIn("1000", output)
        # No payload sub-table should be present
        self.assertNotIn("[ Check Results ]", output)
        self.assertNotIn("[ Domain Information", output)
        self.assertNotIn("[ Result Data ]", output)

    def test_table_format_no_pretty_tsv(self) -> None:
        """Verify TABLE output format with --no-pretty emits plain tab-separated (TSV) format."""
        check_data = {"example.nz": {"avail": True, "reason": None}}
        result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<raw_response_secret/>",
            result_data=check_data,
            client_transaction_id="cl-001",
        )
        output = self.cli_table_raw.format_output(result)
        self.assertIsInstance(output, str)
        # Verify TSV structure for master and sub-table sections
        lines = output.splitlines()
        self.assertIn("Field\tValue", lines)
        self.assertIn("code\t1000", lines)
        self.assertIn("client_transaction_id\tcl-001", lines)
        self.assertIn("Entity\tAvailable\tReason", lines)
        self.assertIn("example.nz\tYes\tNone", lines)
        # Omission of raw_response
        self.assertNotIn("raw_response", output)
        self.assertNotIn("<raw_response_secret/>", output)
        # No ASCII box decorations in TSV
        self.assertNotIn("+--", output)
        self.assertNotIn("| Field", output)

    def test_table_format_cell_wrapping(self) -> None:
        """Verify format_table wraps cells and preserves content when max_width is constrained."""
        long_message = "This is a very long error message that exceeds standard narrow column limits."
        result = EppResultData(
            code=2000,
            message=long_message,
            raw_response="<raw/>",
            result_data={"key": "value"},
        )
        # Force table formatting with narrow max_width
        output = format_table(result, max_width=50)
        self.assertIn("Field", output)
        self.assertIn("Value", output)
        # Content should still be present despite cell wrapping across lines
        self.assertIn("This is a very long", output)
        self.assertIn("exceeds standard", output)
        # Grid border and row lines must not exceed the max width
        for line in output.splitlines():
            if line.startswith(("+", "|")):
                self.assertLessEqual(len(line), 50)

        # Three-column check results sub-table with long domain and long reason at constrained width
        check_result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<raw/>",
            result_data={
                "a-very-long-example-domain.co.nz": {
                    "avail": False,
                    "reason": "This is a longer reason explaining why it is not available in registry",
                },
            },
        )
        check_output = format_table(check_result, max_width=50)
        self.assertIn("Entity", check_output)
        self.assertIn("Available", check_output)
        self.assertIn("Reason", check_output)
        self.assertIn("a-very-long-example-domai", check_output)
        self.assertIn("longer", check_output)
        for line in check_output.splitlines():
            if line.startswith(("+", "|")):
                self.assertLessEqual(len(line), 50)

    def test_table_format_decodes_resdata_renew_payload(self) -> None:
        """Verify TABLE and TSV formats decode resData renew payload when result_data is None."""
        raw_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response>'
            '<result code="1000"><msg>Command completed successfully</msg></result>'
            '<resData>'
            '<domain:renData xmlns:domain="urn:ietf:params:xml:ns:domain-1.0">'
            '<domain:name>example.nz</domain:name>'
            '<domain:exDate>2027-05-14T08:30:00.0Z</domain:exDate>'
            '</domain:renData>'
            '</resData>'
            '<trID><clTRID>cl-123</clTRID><svTRID>sv-456</svTRID></trID>'
            '</response></epp>'
        )
        result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response=raw_xml,
            result_data=None,
            client_transaction_id="cl-123",
            server_transaction_id="sv-456",
        )
        # TABLE output
        table_output = self.cli_table.format_output(result)
        self.assertIn("[ EPP Response ]", table_output)
        self.assertIn("[ Renew Data ]", table_output)
        self.assertIn("name", table_output)
        self.assertIn("example.nz", table_output)
        self.assertIn("exDate", table_output)
        self.assertIn("2027-05-14T08:30:00.0Z", table_output)

        # TSV output
        tsv_output = self.cli_table_raw.format_output(result)
        self.assertIn("name\texample.nz", tsv_output)
        self.assertIn("exDate\t2027-05-14T08:30:00.0Z", tsv_output)

    def test_table_format_decodes_resdata_transfer_payload(self) -> None:
        """Verify TABLE format decodes resData transfer payload when result_data is None."""
        raw_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response>'
            '<result code="1001"><msg>Action pending</msg></result>'
            '<resData>'
            '<domain:trnData xmlns:domain="urn:ietf:params:xml:ns:domain-1.0">'
            '<domain:name>example.nz</domain:name>'
            '<domain:trStatus>pending</domain:trStatus>'
            '<domain:reID>ClientX</domain:reID>'
            '<domain:reDate>2024-04-03T22:00:00.0Z</domain:reDate>'
            '<domain:exDate>2025-04-03T22:00:00.0Z</domain:exDate>'
            '</domain:trnData>'
            '</resData>'
            '<trID><clTRID>cl-123</clTRID><svTRID>sv-456</svTRID></trID>'
            '</response></epp>'
        )
        result = EppResultData(
            code=1001,
            message="Action pending",
            raw_response=raw_xml,
            result_data=None,
        )
        table_output = self.cli_table.format_output(result)
        self.assertIn("[ Transfer Data ]", table_output)
        self.assertIn("pending", table_output)
        self.assertIn("ClientX", table_output)

    def test_table_format_fallback_on_undecodable_xml_payload(self) -> None:
        """Verify TABLE format falls back to XML when response contains an undecodable extension payload."""
        raw_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response>'
            '<result code="1000"><msg>Success</msg></result>'
            '<extension>'
            '<custom:ext xmlns:custom="urn:ietf:params:xml:ns:custom">'
            '<custom:complexData><custom:item id="1">value</custom:item></custom:complexData>'
            '</custom:ext>'
            '</extension>'
            '<trID><clTRID>cl-123</clTRID><svTRID>sv-456</svTRID></trID>'
            '</response></epp>'
        )
        result = EppResultData(
            code=1000,
            message="Success",
            raw_response=raw_xml,
            result_data=None,
        )
        output = self.cli_table.format_output(result)
        self.assertIn("<custom:complexData>", output)
        self.assertIn("<custom:item", output)

    def test_table_format_fallback_to_xml(self) -> None:
        """Verify TABLE output format falls back to XML when input is not an EppResultData instance."""
        raw_xml = '<?xml version="1.0"?><greeting><svID>TestRegistry</svID></greeting>'
        output = self.cli_table.format_output(raw_xml)
        self.assertIn("<greeting>", output)
        self.assertIn("<svID>", output)
        self.assertIn("TestRegistry", output)

    def test_table_format_fallback_on_exception(self) -> None:
        """Verify TABLE output format falls back to XML if table formatting raises an unexpected error."""
        result = EppResultData(
            code=1000,
            message="Success",
            raw_response="<fallback_xml/>",
            result_data=None,
        )
        with patch("pyepp.cli.cli.format_table", side_effect=RuntimeError("formatting crash")):
            output = self.cli_table.format_output(result)
            self.assertIn("<fallback_xml/>", output)

    def test_table_format_case_insensitivity(self) -> None:
        """Verify output_format lowercase 'table' is normalized to 'TABLE'."""
        cli = PyEppCli(
            "localhost",
            "700",
            None,
            None,
            "user",
            "pass",
            [],
            output_format="table",
            no_pretty=False,
        )
        self.assertEqual(cli.output_format, "TABLE")
        result = EppResultData(
            code=1000,
            message="Success",
            raw_response="<raw/>",
            result_data=None,
        )
        output = cli.format_output(result)
        self.assertIn("| Field", output)
        self.assertIn("1000", output)

    def test_cli_runner_table_flags_and_output(self) -> None:
        """Verify CLI runner accepts -o table, --output-format table and outputs ASCII table."""
        runner = CliRunner()
        check_data = {
            "domain1.nz": {"avail": False, "reason": "Registered"},
        }
        mock_result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<raw/>",
            result_data=check_data,
        )

        for flag in ["-o", "--output-format"]:
            with patch("pyepp.domain.Domain.check", return_value=mock_result):
                result = runner.invoke(
                    pyepp_cli,
                    [
                        "--server",
                        "localhost",
                        "--port",
                        "700",
                        "--user",
                        "user",
                        "--password",
                        "pass",
                        flag,
                        "table",
                        "--dry-run",
                        "domain",
                        "check",
                        "domain1.nz",
                    ],
                )
                self.assertEqual(result.exit_code, 0)
                self.assertIn("| Field", result.output)
                self.assertIn("| Value", result.output)
                self.assertIn("1000", result.output)

    def test_cli_runner_table_no_pretty(self) -> None:
        """Verify CLI runner with -o table --no-pretty outputs TSV format."""
        runner = CliRunner()
        check_data = {
            "domain1.nz": {"avail": True, "reason": None},
        }
        mock_result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<raw/>",
            result_data=check_data,
        )

        with patch("pyepp.domain.Domain.check", return_value=mock_result):
            result = runner.invoke(
                pyepp_cli,
                [
                    "--server",
                    "localhost",
                    "--port",
                    "700",
                    "--user",
                    "user",
                    "--password",
                    "pass",
                    "-o",
                    "table",
                    "--no-pretty",
                    "--dry-run",
                    "domain",
                    "check",
                    "domain1.nz",
                ],
            )
            self.assertEqual(result.exit_code, 0)
            self.assertIn("Field\tValue", result.output)
            self.assertIn("code\t1000", result.output)

    def test_cli_runner_rejects_removed_dash_dash_o_flag(self) -> None:
        """Verify CLI runner rejects removed --o flag as an unrecognized option."""
        runner = CliRunner()
        result = runner.invoke(
            pyepp_cli,
            [
                "--server",
                "localhost",
                "--port",
                "700",
                "--user",
                "user",
                "--password",
                "pass",
                "--o",
                "table",
            ],
        )
        self.assertNotEqual(result.exit_code, 0)
        self.assertIn("No such option", result.output)
        self.assertIn("--o", result.output)

    def test_table_and_tsv_format_contact_with_additional_postal_info(self) -> None:
        """Verify TABLE and TSV formats include additional_postal_info when populated on ContactData."""
        contact = ContactData(
            id="sh8013",
            email="jdoe@example.nz",
            postal_info=PostalInfoData(
                name="Local Doe",
                type="loc",
                address=AddressData(city="Wellington", country_code="NZ"),
            ),
            additional_postal_info=PostalInfoData(
                name="Intl Doe",
                type="int",
                address=AddressData(city="New York", country_code="US"),
            ),
        )
        result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response="<raw/>",
            result_data=contact,
        )
        table_output = self.cli_table.format_output(result)
        self.assertIn("additional_postal_info", table_output)
        self.assertIn("Local Doe", table_output)
        self.assertIn("Intl Doe", table_output)

        tsv_output = self.cli_table_raw.format_output(result)
        self.assertIn("additional_postal_info\t", tsv_output)
        self.assertIn("Intl Doe", tsv_output)

    def test_table_and_tsv_format_poll_with_response_data(self) -> None:
        """Verify TABLE and TSV formats render nested response_data on ServiceMessageQueueData."""
        from pyepp.poll import ServiceMessageQueueData, ServiceMessageData

        queue_data = ServiceMessageQueueData(
            message_count=1,
            message_id="MSG-1",
            queue_date="2024-04-03T22:00:00Z",
            messages=[ServiceMessageData(language="en", message="Transfer requested.")],
            response_data={
                "trnData": {"name": "example.nz", "trStatus": "pending"},
            },
        )
        result = EppResultData(
            code=1301,
            message="Command completed successfully; ack to dequeue",
            raw_response="<raw/>",
            result_data=queue_data,
        )
        table_output = self.cli_table.format_output(result)
        self.assertIn("response_data", table_output)
        self.assertIn("trnData:", table_output)
        self.assertIn("name: example.nz", table_output)

        tsv_output = self.cli_table_raw.format_output(result)
        self.assertIn("response_data\t", tsv_output)
        self.assertIn("example.nz", tsv_output)

    def test_table_and_tsv_strip_ansi_and_c1_control_characters(self) -> None:
        """Verify TABLE and TSV formats strip ANSI/C1 terminal control sequences (CWE-150)."""
        from pyepp.poll import ServiceMessageQueueData, ServiceMessageData

        queue_data = ServiceMessageQueueData(
            message_count=1,
            message_id="MSG-\x1b[31m1",
            queue_date="2024-04-03T22:00:00Z",
            messages=[
                ServiceMessageData(
                    language="en", message="Alert\x07\x9b32m from registry\r\nline2"
                )
            ],
            response_data={
                "trn\x1b[31mData": {
                    "na\x9bme": "example.nz\x1b[2J\x07",
                    "items": ["first\x1b[33mitem", {"sub\x07key": "val\x1b[0m"}],
                },
            },
        )
        result = EppResultData(
            code=1301,
            message="Command\x1b[31m completed\x07",
            raw_response="<raw/>",
            result_data=queue_data,
        )

        table_output = self.cli_table.format_output(result)
        # Control bytes (ESC, BEL, C1 0x9B, CR) are stripped so payloads become inert text;
        # title headers remain ANSI-styled via click.style.
        self.assertIn("Command[31m completed", table_output)
        self.assertIn("MSG-[31m1", table_output)
        self.assertIn("Alert32m from registry", table_output)
        self.assertIn("trn[31mData:", table_output)
        self.assertIn("name: example.nz[2J", table_output)
        self.assertIn("- first[33mitem", table_output)
        self.assertIn("subkey: val[0m", table_output)
        self.assertNotIn("\x1b[31m", table_output)
        self.assertNotIn("\x1b[2J", table_output)
        self.assertNotIn("\x1b[33m", table_output)
        self.assertNotIn("\x9b", table_output)
        self.assertNotIn("\x07", table_output)
        self.assertNotIn("\r", table_output)

        tsv_output = self.cli_table_raw.format_output(result)
        self.assertIn("Command[31m completed", tsv_output)
        self.assertIn("trn[31mData:", tsv_output)
        self.assertIn("name: example.nz[2J", tsv_output)
        self.assertNotIn("\x1b", tsv_output)
        self.assertNotIn("\x9b", tsv_output)
        self.assertNotIn("\x07", tsv_output)


class CliConfigTest(unittest.TestCase):
    """
    Test suite for reading CLI configuration and default output format.
    """

    def tearDown(self) -> None:
        # Reset config to defaults
        load_config()

    def test_load_config_default_output_format_is_xml(self) -> None:
        """Verify load_config defaults output_format to XML when not present in config."""
        with tempfile.NamedTemporaryFile("w", delete=False) as tf:
            tf.write("[pyepp]\nserver=localhost\nport=700\nuser=u\npassword=p\n")
            cfg_path = tf.name

        try:
            load_config(cfg_path)
            self.assertEqual(CONTEXT_SETTINGS["default_map"]["output_format"], "XML")
        finally:
            if os.path.exists(cfg_path):
                os.remove(cfg_path)

    def test_load_config_reads_output_format(self) -> None:
        """Verify load_config sets output_format from configuration file and applies to CLI."""
        with tempfile.NamedTemporaryFile("w", delete=False) as tf:
            tf.write("[pyepp]\nserver=localhost\nport=700\nuser=u\npassword=p\noutput_format=TABLE\n")
            cfg_path = tf.name

        try:
            load_config(cfg_path)
            self.assertEqual(CONTEXT_SETTINGS["default_map"]["output_format"], "TABLE")

            runner = CliRunner()
            check_data = {"test.nz": {"avail": True, "reason": None}}
            mock_result = EppResultData(
                code=1000,
                message="Command completed successfully",
                raw_response="<raw/>",
                result_data=check_data,
            )
            with patch("pyepp.domain.Domain.check", return_value=mock_result):
                # Run WITHOUT specifying -o flag; should pick up TABLE from config.ini
                result = runner.invoke(
                    pyepp_cli,
                    [
                        "--dry-run",
                        "domain",
                        "check",
                        "test.nz",
                    ],
                )
                self.assertEqual(result.exit_code, 0)
                self.assertIn("[ EPP Response ]", result.output)
                self.assertIn("[ Check Results ]", result.output)
                self.assertIn("test.nz", result.output)
        finally:
            if os.path.exists(cfg_path):
                os.remove(cfg_path)

    def test_load_config_cli_flag_overrides_config_file(self) -> None:
        """Verify explicit CLI -o flag overrides output_format in configuration file."""
        with tempfile.NamedTemporaryFile("w", delete=False) as tf:
            tf.write("[pyepp]\nserver=localhost\nport=700\nuser=u\npassword=p\noutput_format=TABLE\n")
            cfg_path = tf.name

        try:
            load_config(cfg_path)
            runner = CliRunner()
            check_data = {"test.nz": {"avail": True, "reason": None}}
            mock_result = EppResultData(
                code=1000,
                message="Command completed successfully",
                raw_response="<raw/>",
                result_data=check_data,
            )
            with patch("pyepp.domain.Domain.check", return_value=mock_result):
                # Pass -o MIN to override TABLE config
                result = runner.invoke(
                    pyepp_cli,
                    [
                        "-o",
                        "MIN",
                        "--dry-run",
                        "domain",
                        "check",
                        "test.nz",
                    ],
                )
                self.assertEqual(result.exit_code, 0)
                self.assertNotIn("[ EPP Response ]", result.output)
                self.assertIn(pprint.pformat(check_data), result.output)
        finally:
            if os.path.exists(cfg_path):
                os.remove(cfg_path)

    def test_cli_autocompletion_suppresses_config_permission_warning(self) -> None:
        """Verify CLI autocompletion does not emit config file permission warnings."""
        _clear_warned_permission_paths()
        with tempfile.NamedTemporaryFile("w", delete=False) as tf:
            tf.write("[default]\nserver=test.server\n")
            cfg_path = tf.name

        try:
            if os.name == "posix":
                os.chmod(cfg_path, 0o644)
            load_config(cfg_path)
            runner = CliRunner()
            with patch("click.echo") as mock_echo:
                result = runner.invoke(
                    pyepp_cli,
                    env={
                        "_PYEPP_COMPLETE": "bash_complete",
                        "COMP_WORDS": "pyepp do",
                        "COMP_CWORD": "1",
                    },
                )
                self.assertEqual(result.exit_code, 0)
                self.assertIn("plain,domain", result.output)
                self.assertNotIn("accessible by other users", result.output)
                # Ensure click.echo was not invoked with permission warning
                for call in mock_echo.call_args_list:
                    self.assertNotIn("accessible by other users", str(call))
        finally:
            if os.path.exists(cfg_path):
                os.remove(cfg_path)
            load_config()

    def test_cli_timeout_option_passed_to_pyepp_cli(self) -> None:
        """Verify --timeout CLI flag is parsed and passed to PyEppCli."""
        runner = CliRunner()
        with patch("pyepp.cli.cli.PyEppCli") as mock_cli_cls:
            mock_cli = MagicMock()
            mock_cli_cls.return_value = mock_cli
            result = runner.invoke(
                pyepp_cli,
                [
                    "--server", "localhost",
                    "--port", "700",
                    "--user", "user",
                    "--password", "pass",
                    "--timeout", "18.5",
                    "hello",
                ],
            )
            self.assertEqual(result.exit_code, 0)
            mock_cli_cls.assert_called_once()
            _, kwargs = mock_cli_cls.call_args
            self.assertEqual(kwargs.get("timeout"), 18.5)

    def test_cli_new_password_option_passed_to_pyepp_cli(self) -> None:
        """Verify --new-password CLI flag is parsed and passed to PyEppCli."""
        runner = CliRunner()
        with patch("pyepp.cli.cli.PyEppCli") as mock_cli_cls:
            mock_cli = MagicMock()
            mock_cli_cls.return_value = mock_cli
            result = runner.invoke(
                pyepp_cli,
                [
                    "--server", "localhost",
                    "--port", "700",
                    "--user", "user",
                    "--password", "pass",
                    "--new-password", "NewSecret1!",
                    "contact", "check", "sh4495",
                ],
            )
            self.assertEqual(result.exit_code, 0)
            mock_cli_cls.assert_called_once()
            _, kwargs = mock_cli_cls.call_args
            self.assertEqual(kwargs.get("new_password"), "NewSecret1!")

    def test_new_password_prompt_waits_for_subcommand_validation(self) -> None:
        args = [
            "--server", "localhost", "--port", "700", "--user", "user", "--password", "pass",
            "--prompt-new-password",
        ]
        for command, code, message in (
            (["shell", "--help"], 0, "Usage:"),
            (["contact", "check", "--help"], 0, "Usage:"),
            (["contact", "check"], 2, "Missing argument"),
            (["shell", "--invalid"], 2, "No such option"),
        ):
            with self.subTest(command=command), patch.object(EppCommunicator, "connect") as connect:
                result = CliRunner().invoke(pyepp_cli, args + command, input="")
                self.assertEqual(result.exit_code, code, result.output)
                self.assertIn(message, result.output)
                self.assertNotIn("New password", result.output)
                connect.assert_not_called()

    def test_new_password_prompt_hides_and_confirms_input(self) -> None:
        args = [
            "--server", "localhost", "--port", "700", "--user", "user", "--password", "pass",
            "--prompt-new-password", "contact", "check", "sh4495",
        ]
        with patch.object(EppCommunicator, "connect") as connect, patch.object(
            EppCommunicator, "login"
        ) as login, patch.object(PyEppCli, "logout"), patch.object(
            EppCommunicator, "execute",
            return_value=EppResultData(code=1000, message="OK", raw_response="<epp/>", result_data=None),
        ):
            with patch("click.prompt", wraps=click.prompt) as prompt:
                connect.side_effect = lambda: prompt.assert_called_once()
                result = CliRunner().invoke(pyepp_cli, args, input="firstTry\nwrong\nsecret123\nsecret123\n")
        self.assertEqual(result.exit_code, 0, result.output)
        login.assert_called_once()
        self.assertEqual(login.call_args.kwargs["new_password"], "secret123")
        self.assertNotIn("secret123", result.output)
        self.assertNotIn("firstTry", result.output)

    def test_run_rejects_invalid_xml_before_rotation(self) -> None:
        args = ["--server", "localhost", "--port", "700", "--user", "user", "--password", "pass"]
        envelope = '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">{}</epp>'
        for xml in (
            "", "<not-epp", b"\xff", "<other><command/></other>",
            envelope.format("<response/>"), envelope.format("<command/>"),
            envelope.format("<hello><poll/></hello>"),
            envelope.format("<hello>text</hello>"),
            envelope.format('<extension><ping xmlns="urn:example"/>text</extension>'),
            envelope.format("<extension/>"),
            envelope.format("<extension><poll/></extension>"),
            envelope.format('<extension><ping xmlns=""/></extension>'),
            envelope.format("<command><poll/></command><command><poll/></command>"),
            "<!DOCTYPE epp>" + envelope.format("<command><poll/></command>"),
        ):
            for option in (["--prompt-new-password"], ["--new-password", "NewSecret1!"]):
                with self.subTest(xml=xml, option=option), patch("click.prompt") as prompt, patch.object(
                    EppCommunicator, "connect"
                ) as connect, patch.object(EppCommunicator, "login") as login:
                    result = CliRunner().invoke(pyepp_cli, args + option + ["run", "-"], input=xml)
                    self.assertEqual(result.exit_code, 2, result.output)
                    self.assertIn("EPP", result.output)
                    prompt.assert_not_called()
                    connect.assert_not_called()
                    login.assert_not_called()

    def test_run_rejects_invalid_operation_sequence_before_login(self) -> None:
        args = ["--server", "localhost", "--port", "700", "--user", "user", "--password", "pass"]
        op = '<poll op="req"/>'
        ext = '<extension><x:option xmlns:x="urn:example"/></extension>'
        trid = '<clTRID>cmd-123</clTRID>'
        for body in (
            trid, ext, "<bogus/>", "<hello/>", '<poll xmlns="urn:other" op="req"/>',
            "<check/>", "<login/>", "<poll/>", '<poll op="ack"/>', '<poll op="wrong"/>',
            '<transfer op="unknown"><x:transfer xmlns:x="urn:test"/></transfer>',
            "<info><check/></info>", "<logout><poll/></logout>", op + "\u00a0",
            '<logout xmlns=""/>', op + op, ext + op, trid + op, op + trid + ext,
            op + ext + ext, op + trid + trid, op + "<bogus/>", op + "<extension/>",
            op + "<extension><logout/></extension>", op + "<extension>text</extension>",
            op + "<clTRID/>", op + "<clTRID><logout/></clTRID>",
            op + '<clTRID xmlns="urn:other">cmd-123</clTRID>',
        ):
            xml = f'<epp xmlns="urn:ietf:params:xml:ns:epp-1.0"><command>{body}</command></epp>'
            for options in (["--prompt-new-password"], ["--new-password", "NewSecret1!"]):
                with self.subTest(body=body, options=options), patch("click.prompt") as prompt, patch.object(
                    EppCommunicator, "connect"
                ) as connect, patch.object(EppCommunicator, "login") as login:
                    result = CliRunner().invoke(pyepp_cli, args + options + ["run", "-"], input=xml)
                    prompt.assert_not_called()
                    connect.assert_not_called()
                    login.assert_not_called()
                    self.assertEqual(result.exit_code, 2, result.output)
                    self.assertIn("EPP", result.stderr)

    def test_live_run_rejects_raw_login_before_connecting(self) -> None:
        xml = ('<epp xmlns="urn:ietf:params:xml:ns:epp-1.0"><command><login>'
               '<clID>user1</clID><pw>OldSecret1</pw><newPW>NewSecret2</newPW>'
               '<options><version>1.0</version><lang>en</lang></options>'
               '<svcs><objURI>urn:example</objURI></svcs></login></command></epp>')
        args = ["--server", "localhost", "--port", "700", "--user", "user", "--password", "pass"]
        for options in ([], ["--new-password", "NewSecret1!"], ["--prompt-new-password"]):
            with self.subTest(options=options), patch("click.prompt") as prompt, patch.object(
                EppCommunicator, "connect"
            ) as connect, patch.object(EppCommunicator, "login") as login:
                result = CliRunner().invoke(pyepp_cli, args + options + ["run", "-"], input=xml)
                self.assertEqual(result.exit_code, 2, result.output)
                self.assertIn("authenticates automatically", result.stderr)
                self.assertNotIn("Secret", result.output)
                prompt.assert_not_called()
                connect.assert_not_called()
                login.assert_not_called()

    def test_raw_logout_closes_connection_once(self) -> None:
        cli = PyEppCli("localhost", "700", None, None, "user", "pass", [], "XML", False)
        sock = cli.epp._ssl_socket = MagicMock()
        cli.epp.greeting = b"greeting"
        response = b'<epp><response><result code="1500"><msg>Bye</msg></result></response></epp>'
        xml = '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0"><command><logout/></command></epp>'
        with patch.object(cli.epp, "connect"), patch.object(cli.epp, "login"), patch.object(
            cli.epp, "_execute_command", return_value=response
        ) as send:
            self.assertIn("Bye", cli.execute(xml))
        send.assert_called_once_with(xml)
        sock.close.assert_called_once()
        self.assertIsNone(cli.last_logout_error)

    def test_run_accepts_core_operation_payloads(self) -> None:
        operations = ['<poll op="ack" msgID="123"/>', '<logout/>', '<logout> </logout>']
        for name in ("check", "create", "delete", "info", "renew", "transfer", "update"):
            attrs = ' op="request"' if name == "transfer" else ""
            operations.append(f'<{name}{attrs}><d:{name} xmlns:d="urn:example"/></{name}>')
        for operation in operations:
            xml = (f'<epp xmlns="urn:ietf:params:xml:ns:epp-1.0"><command>{operation}'
                   '<clTRID>transaction-id</clTRID></command></epp>')
            with self.subTest(operation=operation):
                self.assertEqual(_validate_raw_command(xml.encode()), "command")

    def test_run_accepts_optional_extension_then_transaction_id(self) -> None:
        args = ["--server", "localhost", "--port", "700", "--user", "user", "--password", "pass",
                "run", "-"]
        ext = '<extension><x:option xmlns:x="urn:example"/></extension>'
        trid = '<clTRID>cmd-123</clTRID>'
        for suffix in (ext, trid, ext + trid):
            xml = ('<epp xmlns="urn:ietf:params:xml:ns:epp-1.0"><command>'
                   f'<poll op="req"/>{suffix}</command></epp>')
            with self.subTest(suffix=suffix), patch.object(EppCommunicator, "connect"), patch.object(
                EppCommunicator, "login"
            ) as login, patch.object(PyEppCli, "logout"), patch.object(
                EppCommunicator, "execute",
                return_value=EppResultData(code=1000, message="OK", raw_response="<epp/>", result_data=None),
            ) as execute:
                result = CliRunner().invoke(pyepp_cli, args, input=xml)
                self.assertEqual(result.exit_code, 0, result.output)
                login.assert_called_once()
                execute.assert_called_once_with(xml)

    def test_run_valid_prefixed_command_rotates_and_preserves_xml(self) -> None:
        xml = ('<?xml version="1.0" encoding="UTF-8"?>'
               '<e:epp xmlns:e="urn:ietf:params:xml:ns:epp-1.0"><e:command>'
               '<e:poll op="req"/></e:command></e:epp>')
        args = ["--server", "localhost", "--port", "700", "--user", "user", "--password", "pass",
                "--new-password", "NewSecret1!", "run", "-"]
        with patch.object(EppCommunicator, "connect"), patch.object(
            EppCommunicator, "login"
        ) as login, patch.object(PyEppCli, "logout"), patch.object(
            EppCommunicator, "execute",
            return_value=EppResultData(code=1000, message="OK", raw_response="<epp/>", result_data=None),
        ) as execute:
            result = CliRunner().invoke(pyepp_cli, args, input=xml)
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(login.call_args.kwargs["new_password"], "NewSecret1!")
        execute.assert_called_once_with(xml)

    def test_run_hello_returns_greeting_without_authentication(self) -> None:
        args = ["--server", "localhost", "--port", "700", "--user", "user", "--password", "pass"]
        greeting = b'<epp xmlns="urn:ietf:params:xml:ns:epp-1.0"><greeting><svID>Test</svID></greeting></epp>'
        for options in ([], ["--new-password", "NewSecret1!"], ["--prompt-new-password"]):
            with self.subTest(options=options), patch("click.prompt") as prompt, patch.object(
                EppCommunicator, "connect"
            ) as connect, patch.object(EppCommunicator, "disconnect") as disconnect, patch.object(
                EppCommunicator, "_execute_command", return_value=greeting
            ) as send:
                xml = '<e:epp xmlns:e="urn:ietf:params:xml:ns:epp-1.0"><e:hello/></e:epp>'
                result = CliRunner().invoke(pyepp_cli, args + options + ["run", "-"], input=xml)
                self.assertEqual(result.exit_code, 0, result.output)
                self.assertEqual(result.stdout.strip(), greeting.decode())
                prompt.assert_not_called()
                connect.assert_called_once()
                disconnect.assert_called_once()
                send.assert_called_once()
                self.assertIn("<hello/>", send.call_args.args[0])
                if options:
                    self.assertIn(options[0] + " has no effect", result.stderr)
                    self.assertNotIn("NewSecret1!", result.output)

    def test_run_accepts_extension(self) -> None:
        args = ["--server", "localhost", "--port", "700", "--user", "user", "--password", "pass",
                "run", "-"]
        xml = ('<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
               '<extension><ext:ping xmlns:ext="urn:example"/></extension></epp>')
        with patch.object(EppCommunicator, "connect"), patch.object(
            EppCommunicator, "login"
        ) as login, patch.object(PyEppCli, "logout"), patch.object(
            EppCommunicator, "execute",
            return_value=EppResultData(code=1000, message="OK", raw_response="<epp/>", result_data=None),
        ) as execute:
            result = CliRunner().invoke(pyepp_cli, args, input=xml)
        self.assertEqual(result.exit_code, 0, result.output)
        login.assert_called_once()
        execute.assert_called_once_with(xml)

    def test_run_dry_run_masks_fragment(self) -> None:
        args = ["--server", "localhost", "--port", "700", "--user", "user", "--password", "pass",
                "--dry-run", "run", "-"]
        xml = "<login><pw>OldSecret1</pw><newPW>NewSecret1</newPW></login>"
        result = CliRunner().invoke(pyepp_cli, args, input=xml)
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertNotIn("Secret1", result.output)
        self.assertEqual(result.output.count("***"), 2)

    def test_invalid_contact_cannot_trigger_password_rotation(self) -> None:
        args = ["--server", "localhost", "--port", "700", "--user", "user", "--password", "pass"]
        command = [
            "contact", "create", "c1", "--email", " ", "--name", "N", "--city", "C",
            "--country-code", "NZ",
        ]
        for option in (["--prompt-new-password"], ["--new-password", "NewSecret1!"]):
            with self.subTest(option=option), patch("click.prompt") as prompt, patch.object(
                EppCommunicator, "connect"
            ) as connect, patch.object(EppCommunicator, "login") as login:
                result = CliRunner().invoke(pyepp_cli, args + option + command)
                self.assertIn("requires 'email'", str(result.exception))
                prompt.assert_not_called()
                connect.assert_not_called()
                login.assert_not_called()

    def test_invalid_rotation_token_rejected_before_connect(self) -> None:
        args = ["--server", "localhost", "--port", "700", "--user", "user", "--password", "pass"]
        for option in (["--prompt-new-password"], ["--new-password", " NewPass1 "]):
            with self.subTest(option=option), patch.object(EppCommunicator, "connect") as connect:
                result = CliRunner().invoke(
                    pyepp_cli, args + option + ["contact", "check", "c1"],
                    input=" NewPass1 \n NewPass1 \n",
                )
                if "--prompt-new-password" in option:
                    self.assertEqual(result.exit_code, 1, result.output)
                    self.assertNotIn("Usage:", result.output)
                else:
                    self.assertEqual(result.exit_code, 2, result.output)
                self.assertNotIn("NewPass1", result.output)
                connect.assert_not_called()

    def test_new_password_prompt_rejects_conflicting_options(self) -> None:
        result = CliRunner().invoke(
            pyepp_cli, ["--prompt-new-password", "--new-password", "secret123", "shell"]
        )
        self.assertEqual(result.exit_code, 2)
        self.assertIn("Use only one of --new-password and --prompt-new-password", result.stderr)
        self.assertNotIn("secret123", result.output)

    def test_new_password_prompt_skipped_in_dry_run(self) -> None:
        with patch("click.prompt") as prompt, patch("pyepp.cli.shell.shell_command.callback"):
            result = CliRunner().invoke(
                pyepp_cli, ["--prompt-new-password", "--dry-run", "shell"]
            )
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("--prompt-new-password has no effect", result.stderr)
        prompt.assert_not_called()

    def test_cli_new_password_rejects_empty_value(self) -> None:
        """Verify --new-password rejects empty/whitespace-only values with a usage error."""
        runner = CliRunner()
        for empty_val in ("", "   "):
            result = runner.invoke(
                pyepp_cli,
                [
                    "--server", "localhost",
                    "--port", "700",
                    "--user", "user",
                    "--password", "pass",
                    "--new-password", empty_val,
                    "hello",
                ],
            )
            self.assertEqual(result.exit_code, 2)
            self.assertIn("must not be empty", result.output)

    def test_cli_new_password_ignored_without_authentication(self) -> None:
        """Commands without a login warn and discard the proposed password."""
        runner = CliRunner()
        for command in (["hello"], ["profile", "list"]):
            with self.subTest(command=command), patch(
                "pyepp.cli.cli.PyEppCli"
            ) as mock_cli_cls, patch("pyepp.cli.profile.load_all_profiles", return_value={}):
                result = runner.invoke(
                    pyepp_cli,
                    [
                        "--server", "localhost",
                        "--port", "700",
                        "--user", "user",
                        "--password", "pass",
                        "--new-password", "NewSecret1!",
                        *command,
                    ],
                )
                self.assertEqual(result.exit_code, 0)
                self.assertIn("no effect", result.stderr)
                self.assertIn(command[0], result.stderr)
                self.assertIsNone(mock_cli_cls.call_args.kwargs["new_password"])

    def test_cli_new_password_warns_for_dry_run(self) -> None:
        """Verify --new-password warns on stderr that --dry-run never contacts the server."""
        runner = CliRunner()
        with patch("pyepp.cli.cli.PyEppCli") as mock_cli_cls:
            mock_cli_cls.return_value = MagicMock()
            result = runner.invoke(
                pyepp_cli,
                [
                    "--server", "localhost",
                    "--port", "700",
                    "--user", "user",
                    "--password", "pass",
                    "--new-password", "NewSecret1!",
                    "--dry-run",
                    "contact", "check", "sh4495",
                ],
            )
            self.assertEqual(result.exit_code, 0)
            self.assertIn("no effect", result.stderr)
            self.assertIn("--dry-run", result.stderr)

    def test_cli_new_password_sent_on_login_command(self) -> None:
        """Verify --new-password really sends <newPW> in the login of a logging-in command."""
        runner = CliRunner()
        sent_commands: list[str] = []

        def fake_connect(self):
            self._ssl_socket = MagicMock()
            self.greeting = b"greeting"

        def fake_execute_command(self, cmd):
            sent_commands.append(cmd)
            match = re.search(r"<clTRID>([^<]+)</clTRID>", cmd)
            trid = match.group(1) if match else ""
            response = (
                '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
                '<response><result code="1000">'
                "<msg>Command completed successfully</msg></result>"
                f"<trID><clTRID>{trid}</clTRID><svTRID>SV-1</svTRID></trID>"
                "</response></epp>"
            )
            return response.encode("utf-8")

        with patch.object(EppCommunicator, "connect", fake_connect), patch.object(
            EppCommunicator, "_execute_command", fake_execute_command
        ):
            result = runner.invoke(
                pyepp_cli,
                [
                    "--server", "localhost",
                    "--port", "700",
                    "--user", "user",
                    "--password", "pass",
                    "--new-password", "NewSecret1!",
                    "contact", "check", "sh4495",
                ],
            )

        self.assertEqual(result.exit_code, 0, result.output)
        # The session logged in exactly once, carrying the rotated password
        login_cmds = [c for c in sent_commands if "<login>" in c]
        self.assertEqual(len(login_cmds), 1)
        self.assertIn("<pw>pass</pw>", login_cmds[0])
        self.assertIn("<newPW>NewSecret1!</newPW>", login_cmds[0])
        # The entity command itself was sent after the successful login
        self.assertTrue(any("<check>" in c for c in sent_commands))
        self.assertNotIn("NewSecret1!", result.output)
        self.assertIn("rotation", result.stderr.lower())
        self.assertNotIn("NewSecret1!", result.stderr)

    def test_cli_new_password_lost_reply_warning_on_stderr(self) -> None:
        """Verify the lost-reply rotation warning reaches stderr at the CLI's default log level."""
        runner = CliRunner()

        def fake_connect(self):
            self._ssl_socket = MagicMock()
            self.greeting = b"greeting"

        def fake_execute_command(self, cmd):
            raise OSError("Connection reset by peer")

        rotation_logger = logging.getLogger("pyepp.rotation")
        self.assertEqual(rotation_logger.level, logging.NOTSET)
        root = logging.getLogger()
        saved_handlers = root.handlers[:]
        saved_level = root.level
        root.handlers = [_DynamicStderrHandler()]
        root.setLevel(logging.ERROR)
        try:
            with patch.object(EppCommunicator, "connect", fake_connect), patch.object(
                EppCommunicator, "_execute_command", fake_execute_command
            ):
                result = runner.invoke(
                    pyepp_cli,
                    [
                        "--server", "localhost",
                        "--port", "700",
                        "--user", "user",
                        "--password", "pass",
                        "--new-password", "NewSecret1!",
                        "contact", "check", "sh4495",
                    ],
                )
        finally:
            root.handlers = saved_handlers
            root.setLevel(saved_level)

        self.assertNotEqual(result.exit_code, 0)
        self.assertEqual(rotation_logger.level, logging.NOTSET)
        self.assertIn("may or may not have applied", result.stderr)
        # The password itself is never printed.
        self.assertNotIn("NewSecret1!", result.stderr)

    def test_cli_new_password_no_warning_on_definite_rejection(self) -> None:
        """Verify the 'rotation state unknown' warning is absent on a definite 2200 rejection."""
        runner = CliRunner()

        def fake_connect(self):
            self._ssl_socket = MagicMock()
            self.greeting = b"greeting"

        def fake_execute_command(self, cmd):
            response = (
                '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
                '<response><result code="2200">'
                "<msg>Authentication error</msg></result>"
                "<trID><clTRID></clTRID><svTRID>SV-1</svTRID></trID>"
                "</response></epp>"
            )
            return response.encode("utf-8")

        root = logging.getLogger()
        saved_handlers = root.handlers[:]
        saved_level = root.level
        root.handlers = [_DynamicStderrHandler()]
        root.setLevel(logging.ERROR)
        try:
            with patch.object(EppCommunicator, "connect", fake_connect), patch.object(
                EppCommunicator, "_execute_command", fake_execute_command
            ):
                result = runner.invoke(
                    pyepp_cli,
                    [
                        "--server", "localhost",
                        "--port", "700",
                        "--user", "user",
                        "--password", "pass",
                        "--new-password", "NewSecret1!",
                        "contact", "check", "sh4495",
                    ],
                )
        finally:
            root.handlers = saved_handlers
            root.setLevel(saved_level)

        self.assertNotEqual(result.exit_code, 0)
        self.assertNotIn("may or may not have applied", result.stderr)

    def test_cli_timeout_rejects_non_positive_values(self) -> None:
        """Verify --timeout flag rejects non-positive values (0 or negative) via FloatRange."""
        runner = CliRunner()
        for invalid_val in ("0", "0.0", "-1", "-5.5"):
            result = runner.invoke(
                pyepp_cli,
                [
                    "--server", "localhost",
                    "--timeout", invalid_val,
                    "hello",
                ],
            )
            self.assertNotEqual(result.exit_code, 0)
            self.assertIn("is not in the range", result.output)

    def test_cli_timeout_envvar_overrides_profile(self) -> None:
        """Verify PYEPP_TIMEOUT environment variable overrides timeout configured in profile."""
        ini_content = """[profile env_timeout]
server = epp.env.test
user = test_user
password = test_pass
timeout = 12.0
"""
        with tempfile.NamedTemporaryFile("w", delete=False) as tf:
            tf.write(ini_content)
            cfg_path = tf.name

        runner = CliRunner()
        try:
            with patch("pyepp.cli.cli.PyEppCli") as mock_cli_cls:
                mock_cli = MagicMock()
                mock_cli_cls.return_value = mock_cli
                result = runner.invoke(
                    pyepp_cli,
                    [
                        "-c", cfg_path,
                        "-p", "env_timeout",
                        "hello",
                    ],
                    env={"PYEPP_TIMEOUT": "35.0"},
                )
                self.assertEqual(result.exit_code, 0)
                mock_cli_cls.assert_called_once()
                _, kwargs = mock_cli_cls.call_args
                self.assertEqual(kwargs.get("timeout"), 35.0)
        finally:
            if os.path.exists(cfg_path):
                os.remove(cfg_path)


if __name__ == "__main__":
    unittest.main()
