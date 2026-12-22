"""
EPP Communicator unit tests
"""
import json
import unittest
from dataclasses import dataclass
from unittest.mock import MagicMock, patch
import sys
import struct
import socket
import ssl
import warnings

from pyepp.command_templates import LOGIN_XML
from pyepp.profiles import Profile
from pyepp.epp import (
    EppCommunicator,
    EppResultData,
    EppCommunicatorException,
    EppDryRunException,
    EppTransactionMismatchException,
    mask_sensitive_xml,
    _find_tag_end,
    _tag_text,
    CLTRID_TAG_REGEX,
)

class EppResultDataTest(unittest.TestCase):
    def test_dunder_methods_and_to_dict(self):
        data = EppResultData(code=1000, message='Success', raw_response='raw', result_data=None)
        # test __setitem__
        data['reason'] = 'No reason'
        # test __getitem__
        self.assertEqual(data['reason'], 'No reason')
        # test __len__
        self.assertTrue(len(data) > 3)
        # test to_dict
        d = data.to_dict()
        self.assertEqual(d['code'], 1000)
        self.assertFalse(data.dry_run)
        self.assertEqual(d['message'], 'Success')

    def test_parsed_xml_equality_and_repr(self):
        from bs4 import BeautifulSoup
        soup = BeautifulSoup('<root><a id="1">test</a></root>', 'xml')
        data_with_xml = EppResultData(
            code=1000,
            message='Success',
            raw_response='raw',
            result_data=None,
            parsed_xml=soup,
        )
        data_without_xml = EppResultData(
            code=1000,
            message='Success',
            raw_response='',
            result_data=None,
        )

        # compare=False ensures equality is unaffected by parsed_xml
        # (even when raw_response differs, here we test that parsed_xml does not affect equality)
        data_matching_fields = EppResultData(
            code=1000,
            message='Success',
            raw_response='raw',
            result_data=None,
            parsed_xml=soup,
        )
        data_matching_other = EppResultData(
            code=1000,
            message='Success',
            raw_response='raw',
            result_data=None,
        )
        self.assertEqual(data_matching_fields, data_matching_other)
        # repr=False ensures parsed_xml does not bloat string representations
        self.assertNotIn("parsed_xml", repr(data_with_xml))
        self.assertIs(data_with_xml.parsed_xml, soup)
        self.assertIsNone(data_without_xml.parsed_xml)

    def test_post_init_populates_parsed_xml(self):
        data = EppResultData(
            code=1000,
            message='Success',
            raw_response='<root><elem>val</elem></root>',
            result_data=None,
        )
        self.assertIsNotNone(data.parsed_xml)
        self.assertEqual(data.parsed_xml.find("elem").text, "val")

    def test_post_init_skips_when_dry_run(self):
        data = EppResultData(
            code=1000,
            message='Success',
            raw_response='<root><elem>val</elem></root>',
            result_data=None,
            dry_run=True,
        )
        self.assertIsNone(data.parsed_xml)

    def test_post_init_skips_when_empty_raw_response(self):
        data = EppResultData(
            code=1000,
            message='Success',
            raw_response='',
            result_data=None,
        )
        self.assertIsNone(data.parsed_xml)

    def test_post_init_parses_bytes_raw_response(self):
        data = EppResultData(
            code=1000,
            message='Success',
            raw_response=b'<root><item>bytes_test</item></root>',
            result_data=None,
        )
        self.assertIsInstance(data.raw_response, str)
        self.assertEqual(data.raw_response, '<root><item>bytes_test</item></root>')
        self.assertIsNotNone(data.parsed_xml)
        self.assertEqual(data.parsed_xml.find('item').text, 'bytes_test')

    def test_post_init_normalizes_bytearray_and_non_ascii_bytes_to_str(self):
        """Normalize bytearray and non-ASCII UTF-8 bytes raw_response to str for JSON safety."""
        utf8_bytes = '<root><item>M\u0101ori</item></root>'.encode('utf-8')
        data = EppResultData(
            code=1000,
            message='Success',
            raw_response=bytearray(utf8_bytes),
            result_data=None,
        )
        self.assertIsInstance(data.raw_response, str)
        self.assertEqual(data.raw_response, '<root><item>M\u0101ori</item></root>')
        self.assertEqual(data.parsed_xml.find('item').text, 'M\u0101ori')
        serialized = json.dumps(data.to_dict())
        self.assertIn('M\\u0101ori', serialized)

        # Invalid UTF-8 bytes must fall back cleanly with replacement chars rather than crashing
        invalid_data = EppResultData(
            code=1000,
            message='Success',
            raw_response=b'<root>\xff\xfe</root>',
            result_data=None,
        )
        self.assertIsInstance(invalid_data.raw_response, str)
        self.assertIn('\ufffd', invalid_data.raw_response)
        json.dumps(invalid_data.to_dict())

    def test_post_init_preserves_explicit_parsed_xml(self):
        from bs4 import BeautifulSoup
        soup = BeautifulSoup('<custom/>', 'xml')
        data = EppResultData(
            code=1000,
            message='Success',
            raw_response='<other/>',
            result_data=None,
            parsed_xml=soup,
        )
        self.assertIs(data.parsed_xml, soup)

    @patch('pyepp.epp.BeautifulSoup', side_effect=Exception('XML parse failure'))
    def test_post_init_exception_handling(self, _mock_bs):
        data = EppResultData(
            code=1000,
            message='Success',
            raw_response='<root/>',
            result_data=None,
        )
        self.assertIsNone(data.parsed_xml)

    def test_to_dict_excludes_parsed_xml_and_is_json_serializable(self):
        from bs4 import BeautifulSoup
        soup = BeautifulSoup('<root><item>test</item></root>', 'xml')
        data = EppResultData(
            code=1000,
            message='Success',
            raw_response='<root><item>test</item></root>',
            result_data=None,
            parsed_xml=soup,
        )
        d = data.to_dict()
        self.assertNotIn('parsed_xml', d)
        serialized = json.dumps(d)
        deserialized = json.loads(serialized)
        self.assertEqual(deserialized['code'], 1000)
        self.assertEqual(deserialized['message'], 'Success')
        self.assertNotIn('parsed_xml', deserialized)

    def test_to_dict_converts_nested_dataclasses_in_result_data(self):
        from bs4 import BeautifulSoup

        @dataclass
        class SubData:
            tag: str

        @dataclass
        class MainData:
            name: str
            sub: SubData
            sub_list: list[SubData]
            sub_map: dict[str, SubData]

        main_data = MainData(
            name='parent',
            sub=SubData(tag='child'),
            sub_list=[SubData(tag='list_item')],
            sub_map={'key': SubData(tag='map_item')},
        )
        soup = BeautifulSoup('<xml/>', 'xml')
        data = EppResultData(
            code=1000,
            message='Success',
            raw_response='<xml/>',
            result_data=main_data,
            parsed_xml=soup,
        )
        d = data.to_dict()
        self.assertNotIn('parsed_xml', d)
        self.assertEqual(d['result_data']['sub'], {'tag': 'child'})
        self.assertEqual(d['result_data']['sub_list'], [{'tag': 'list_item'}])
        self.assertEqual(d['result_data']['sub_map'], {'key': {'tag': 'map_item'}})

        serialized = json.dumps(d)
        deserialized = json.loads(serialized)
        self.assertEqual(deserialized['result_data']['name'], 'parent')

    def test_to_dict_converts_list_and_dict_result_data(self):
        @dataclass
        class Item:
            id: int

        # Test with dict containing dataclasses
        data_dict = EppResultData(
            code=1000,
            message='Success',
            raw_response='<xml/>',
            result_data={'item1': Item(id=1)},
        )
        d_dict = data_dict.to_dict()
        self.assertEqual(d_dict['result_data']['item1'], {'id': 1})
        self.assertIn('"id": 1', json.dumps(d_dict))

        # Test with list containing dataclasses
        data_list = EppResultData(
            code=1000,
            message='Success',
            raw_response='<xml/>',
            result_data=[Item(id=2)],
        )
        d_list = data_list.to_dict()
        self.assertEqual(d_list['result_data'], [{'id': 2}])
        self.assertIn('"id": 2', json.dumps(d_list))


class EppCommunicatorTest(unittest.TestCase):
    def setUp(self):
        self.epp = EppCommunicator('localhost', '700', dry_run=False)

    def test_execute_success_populates_parsed_xml(self):
        self.epp.greeting = b'greeting'
        response_xml = (
            b'<?xml version="1.0" encoding="UTF-8"?>\n'
            b'<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">\n'
            b'  <response>\n'
            b'    <result code="1000">\n'
            b'      <msg>Command completed successfully</msg>\n'
            b'    </result>\n'
            b'    <trID>\n'
            b'      <clTRID>ABC-123</clTRID>\n'
            b'      <svTRID>SRV-456</svTRID>\n'
            b'    </trID>\n'
            b'  </response>\n'
            b'</epp>'
        )
        self.epp._execute_command = MagicMock(return_value=response_xml)
        result = self.epp.execute("<xml/>")
        self.assertEqual(result.code, 1000)
        self.assertEqual(result.client_transaction_id, "ABC-123")
        self.assertEqual(result.server_transaction_id, "SRV-456")
        self.assertIsNotNone(result.parsed_xml)
        self.assertEqual(result.parsed_xml.find("result").get("code"), "1000")

    def test_execute_command_dry_run(self):
        self.epp._dry_run = True
        cmd = "<epp><command><clTRID>TEST-123</clTRID></command></epp>"
        raw = self.epp._execute_command(cmd)
        self.assertEqual(raw, cmd.encode("utf-8"))

    def test_execute_dry_run_with_cltrid(self):
        self.epp._dry_run = True
        cmd = "<epp><command><clTRID>TEST-TRID-123</clTRID></command></epp>"
        result = self.epp.execute(cmd)
        self.assertEqual(result.code, 1000)
        self.assertEqual(result.message, "Dry run")
        self.assertTrue(result.dry_run)
        self.assertEqual(result.raw_response, cmd)
        self.assertEqual(result.client_transaction_id, "TEST-TRID-123")
        self.assertIsNone(result.server_transaction_id)
        self.assertIsNone(result.result_data)
        self.assertIsNotNone(result.parsed_xml)

        # Regression check: to_dict excludes parsed_xml and is JSON-serializable
        d = result.to_dict()
        self.assertNotIn("parsed_xml", d)
        serialized = json.dumps(d)
        self.assertIn('"message": "Dry run"', serialized)

    def test_execute_dry_run_without_cltrid(self):
        self.epp._dry_run = True
        cmd = "<epp><command></command></epp>"
        result = self.epp.execute(cmd)
        self.assertEqual(result.code, 1000)
        self.assertEqual(result.message, "Dry run")
        self.assertTrue(result.dry_run)
        self.assertEqual(result.raw_response, cmd)
        self.assertIsNone(result.client_transaction_id)

    def test_execute_dry_run_invalid_xml(self):
        self.epp._dry_run = True
        cmd = "invalid <xml"
        result = self.epp.execute(cmd)
        self.assertEqual(result.code, 1000)
        self.assertEqual(result.message, "Dry run")
        self.assertTrue(result.dry_run)
        self.assertEqual(result.raw_response, cmd)
        self.assertIsNone(result.client_transaction_id)

    @patch("pyepp.epp.BeautifulSoup", side_effect=Exception("Parsing failed"))
    def test_execute_dry_run_bs4_exception(self, _mock_bs4):
        self.epp._dry_run = True
        cmd = "<epp><command></command></epp>"
        result = self.epp.execute(cmd)
        self.assertEqual(result.code, 1000)
        self.assertEqual(result.message, "Dry run")
        self.assertTrue(result.dry_run)
        self.assertIsNone(result.client_transaction_id)

    def test_dry_run_hello(self):
        self.epp._dry_run = True
        res = self.epp.hello()
        self.assertIn(b"<hello/>", res)

    def test_dry_run_logout_without_socket(self):
        """Verify logout() works safely without an active socket connection in dry_run."""
        self.epp._dry_run = True
        self.epp._socket = None
        result = self.epp.logout()
        self.assertEqual(result.code, 1000)
        self.assertEqual(result.message, "Dry run")
        self.assertTrue(result.dry_run)

    @patch('pyepp.epp.socket.socket')
    @patch('pyepp.epp.ssl.create_default_context')
    def test_connect_dry_run_no_network(self, mock_ssl, mock_socket):
        """Verify connect() returns mock greeting without opening socket or TLS context in dry_run."""
        epp = EppCommunicator('localhost', '700', dry_run=True)
        greeting = epp.connect()
        mock_ssl.assert_not_called()
        mock_socket.assert_not_called()
        self.assertIsNotNone(greeting)
        self.assertEqual(greeting, epp.greeting)
        self.assertIn(b"<svID>DryRun</svID>", greeting)

    @patch('pyepp.epp.socket.socket')
    @patch('pyepp.epp.ssl.create_default_context')
    def test_offline_library_flow(self, mock_ssl, mock_socket):
        """Verify the full library flow (connect -> login -> logout) works offline in dry_run."""
        epp = EppCommunicator('example.com', '700', dry_run=True)
        greeting = epp.connect()
        self.assertIn(b"<svID>DryRun</svID>", greeting)

        login_res = epp.login('testuser', 'testpass')
        self.assertEqual(login_res.code, 1000)
        self.assertTrue(login_res.dry_run)

        logout_res = epp.logout()
        self.assertEqual(logout_res.code, 1000)
        self.assertTrue(logout_res.dry_run)

        mock_ssl.assert_not_called()
        mock_socket.assert_not_called()

    def test_dry_run_exception(self):
        mock_result = EppResultData(
            code=1000,
            message="Dry run",
            raw_response="<xml/>",
            result_data=None,
            dry_run=True,
        )
        exc = EppDryRunException("<xml/>", result=mock_result)
        self.assertEqual(exc.cmd, "<xml/>")
        self.assertEqual(exc.result, mock_result)
        self.assertIn("Dry run: <xml/>", str(exc))

    def test_read_empty_length(self):
        self.epp._ssl_socket = MagicMock()
        self.epp._ssl_socket.read.return_value = b''
        result = self.epp._read()
        self.assertIsNone(result)

    def test_execute_command_no_response(self):
        self.epp._write = MagicMock()
        self.epp._read = MagicMock(return_value=None)
        with self.assertRaises(EppCommunicatorException) as context:
            self.epp._execute_command("test")
        self.assertIn("Cannot connect to server. Please re-login!", str(context.exception))

    @patch('pyepp.epp.ssl.create_default_context')
    def test_connect_exception(self, mock_ssl):
        mock_ssl.side_effect = Exception("SSL Error")
        with self.assertRaises(EppCommunicatorException) as context:
            self.epp.connect()
        self.assertIn("Could not setup a secure connection", str(context.exception))

    def test_execute_not_connected(self):
        self.epp.greeting = None
        self.epp._dry_run = False
        with self.assertRaises(EppCommunicatorException) as context:
            self.epp.execute("<xml/>")
        self.assertIn("The connection to the server has not been established yet!", str(context.exception))

    @patch('pyepp.epp.BeautifulSoup')
    def test_execute_attribute_error_missing_code(self, mock_bs):
        self.epp.greeting = b'greeting'
        self.epp._execute_command = MagicMock(return_value='xml')
        mock_xml = MagicMock()
        mock_result = MagicMock()
        mock_result.get.side_effect = AttributeError("Mock attribute error")
        mock_xml.find.side_effect = lambda tag, *args, **kwargs: mock_result if tag == "result" else MagicMock()
        mock_bs.return_value = mock_xml
        with self.assertRaises(EppCommunicatorException) as context:
            self.epp.execute("<xml/>")
        self.assertIn("Could not get result code.", str(context.exception))

    def test_execute_generic_exception(self):
        self.epp.greeting = b'greeting'
        self.epp._execute_command = MagicMock(side_effect=ValueError("Some value error"))
        with self.assertRaises(EppCommunicatorException) as context:
            self.epp.execute("<xml/>")
        self.assertIn("Some value error", str(context.exception))

    @patch('pyepp.epp.EppCommunicator.execute')
    def test_login_no_extensions(self, mock_execute):
        mock_result = MagicMock()
        mock_result.code = 1000
        mock_execute.return_value = mock_result

        # Call without extensions to hit `if extensions is None: extensions = []`
        result = self.epp.login('user', 'pass')
        self.assertEqual(result.code, 1000)
        self.assertEqual(self.epp.user, 'user')
        sent_command = mock_execute.call_args[0][0]
        self.assertNotIn('<objURI>urn:ietf:params:xml:ns:epp-1.0</objURI>', sent_command)
        self.assertIn('<objURI>urn:ietf:params:xml:ns:domain-1.0</objURI>', sent_command)
        self.assertIn('<objURI>urn:ietf:params:xml:ns:contact-1.0</objURI>', sent_command)
        self.assertIn('<objURI>urn:ietf:params:xml:ns:host-1.0</objURI>', sent_command)

    @patch('pyepp.epp.EppCommunicator.execute')
    def test_login_with_extensions(self, mock_execute):
        mock_result = MagicMock()
        mock_result.code = 1000
        mock_execute.return_value = mock_result
        self.epp.login('user', 'pass', extensions=['urn:ietf:params:xml:ns:secDNS-1.1'])
        self.assertEqual(self.epp.user, 'user')
        sent_command = mock_execute.call_args[0][0]
        self.assertNotIn('<objURI>urn:ietf:params:xml:ns:epp-1.0</objURI>', sent_command)
        self.assertNotIn('urn:ietf:params:xml:ns:urn:', sent_command)
        self.assertEqual(sent_command.count('urn:ietf:params:xml:ns:secDNS-1.1'), 1)

    @patch('pyepp.epp.get_compiled_template')
    @patch('pyepp.epp.EppCommunicator.execute')
    def test_login_uses_cached_template(self, mock_execute, mock_get_template):
        mock_result = MagicMock()
        mock_result.code = 1000
        mock_execute.return_value = mock_result
        mock_tmpl = MagicMock()
        mock_tmpl.render.return_value = "<mock_login/>"
        mock_get_template.return_value = mock_tmpl

        self.epp.login('user', 'pass')
        mock_get_template.assert_called_once_with(LOGIN_XML)
        mock_tmpl.render.assert_called_once_with(
            user='user', password='pass', extensions=[], new_password=None
        )

    @patch('pyepp.epp.EppCommunicator.execute')
    def test_login_with_new_password_renders_newpw(self, mock_execute):
        """login(new_password=...) renders an RFC 5730 §2.9.1.1 <newPW> element after <pw>."""
        mock_result = MagicMock()
        mock_result.code = 1000
        mock_execute.return_value = mock_result

        self.epp.login('user', 'pass', new_password='new-pass')
        sent_command = mock_execute.call_args[0][0]
        self.assertIn('<pw>pass</pw>', sent_command)
        self.assertIn('<newPW>new-pass</newPW>', sent_command)
        # RFC 5730 <login> ordering: <newPW> follows <pw>
        self.assertLess(
            sent_command.index('<pw>pass</pw>'), sent_command.index('<newPW>')
        )

    @patch('pyepp.epp.EppCommunicator.execute')
    def test_login_without_new_password_omits_newpw(self, mock_execute):
        """login() without new_password must not render a <newPW> element."""
        mock_result = MagicMock()
        mock_result.code = 1000
        mock_execute.return_value = mock_result

        self.epp.login('user', 'pass')
        sent_command = mock_execute.call_args[0][0]
        self.assertNotIn('<newPW>', sent_command)

    @patch('pyepp.epp._create_connection')
    @patch('pyepp.epp.ssl.create_default_context')
    def test_connect_with_cert_and_key(self, mock_ssl, mock_create_conn):
        epp = EppCommunicator('localhost', '700', client_cert='cert.pem', client_key='key.pem', dry_run=False)
        mock_context = MagicMock()
        mock_ssl.return_value = mock_context
        epp._read = MagicMock(return_value=b'greeting')
        epp.connect()
        mock_context.load_cert_chain.assert_called_with(certfile='cert.pem', keyfile='key.pem')
        mock_create_conn.assert_called_once_with(('localhost', 700), timeout=10.0)

    @patch('pyepp.epp._create_connection')
    @patch('pyepp.epp.ssl.create_default_context')
    def test_connect_without_cert_and_key(self, mock_ssl, mock_create_conn):
        epp = EppCommunicator('localhost', '700', dry_run=False)
        mock_context = MagicMock()
        mock_ssl.return_value = mock_context
        epp._read = MagicMock(return_value=b'greeting')
        epp.connect()
        mock_context.load_cert_chain.assert_not_called()
        mock_create_conn.assert_called_once_with(('localhost', 700), timeout=10.0)

    @patch('pyepp.epp._create_connection')
    @patch('pyepp.epp.ssl.create_default_context')
    def test_timeout_configuration_and_socket_timeout(self, mock_ssl, mock_create_conn):
        """Verify custom timeout is forwarded to _create_connection and settimeout."""
        epp = EppCommunicator('localhost', '700', timeout=25.0, dry_run=False)
        self.assertEqual(epp.timeout, 25.0)

        mock_context = MagicMock()
        mock_ssl.return_value = mock_context
        mock_wrapped_sock = MagicMock()
        mock_context.wrap_socket.return_value = mock_wrapped_sock
        epp._read = MagicMock(return_value=b'greeting')

        epp.connect()

        mock_create_conn.assert_called_once_with(('localhost', 700), timeout=25.0)
        mock_wrapped_sock.settimeout.assert_called_once_with(25.0)

    def test_timeout_validation_invalid_values(self):
        """Verify invalid timeout values (<=0, NaN, inf, bool, non-numeric) raise ValueError."""
        for invalid_timeout in (0, 0.0, -1, -5.5, float("nan"), float("inf"), float("-inf"), True, False, "invalid"):
            with self.subTest(timeout=invalid_timeout):
                with self.assertRaises(ValueError) as ctx:
                    EppCommunicator('localhost', '700', timeout=invalid_timeout)
                self.assertIn("Timeout must be a positive finite number.", str(ctx.exception))

    def test_timeout_inherited_from_profile(self):
        """Verify timeout configured on Profile object is inherited by EppCommunicator."""
        prof = Profile(name="test_prof", server="epp.example.com", timeout=17.5)
        epp = EppCommunicator(profile=prof)
        self.assertEqual(epp.timeout, 17.5)

    def test_timeout_invalid_from_profile_raises_value_error(self):
        """Verify non-positive timeout on Profile object raises ValueError during EppCommunicator init."""
        prof = Profile(name="test_prof", server="epp.example.com", timeout=-10.0)
        with self.assertRaises(ValueError) as ctx:
            EppCommunicator(profile=prof)
        self.assertIn("Timeout must be a positive finite number.", str(ctx.exception))

    @patch('pyepp.epp._create_connection')
    @patch('pyepp.epp.ssl.create_default_context')
    def test_connect_bracketed_ipv6_literal(self, mock_ssl, mock_create_conn):
        """Verify bracketed IPv6 literal server address has brackets stripped for socket and TLS hostname."""
        epp = EppCommunicator('[2001:db8::1]', '700', timeout=5.0, dry_run=False)
        mock_context = MagicMock()
        mock_ssl.return_value = mock_context
        mock_sock = MagicMock()
        mock_create_conn.return_value = mock_sock
        mock_wrapped_sock = MagicMock()
        mock_context.wrap_socket.return_value = mock_wrapped_sock
        epp._read = MagicMock(return_value=b'greeting')

        epp.connect()

        mock_create_conn.assert_called_once_with(('2001:db8::1', 700), timeout=5.0)
        mock_context.wrap_socket.assert_called_once_with(mock_sock, server_hostname='2001:db8::1')

    @patch('pyepp.epp._create_connection')
    def test_connect_enforces_tls12_floor_without_deprecated_options(self, mock_create_conn):
        """Regression guard: connect() must keep the TLS 1.2 floor and emit no DeprecationWarning.

        Unlike the other connect tests, this one deliberately uses a REAL
        ssl.SSLContext instead of a MagicMock: the DeprecationWarning for the
        deprecated ssl.OP_NO_TLSv1/OP_NO_TLSv1_1 bits is raised by the real
        SSLContext.options setter, which a mock silently absorbs. With
        DeprecationWarnings promoted to errors, reintroducing the deprecated
        options fails this test; the minimum_version assertion catches a
        lowered (or removed) protocol floor.
        """
        epp = EppCommunicator('localhost', '700', dry_run=False)
        mock_create_conn.return_value = MagicMock()
        mock_wrapped_sock = MagicMock()
        epp._read = MagicMock(return_value=b'greeting')

        with warnings.catch_warnings():
            warnings.simplefilter('error', DeprecationWarning)
            # The real context.wrap_socket() would attempt a TLS handshake on
            # the mock socket, so stub only that method on the real class.
            with patch.object(ssl.SSLContext, 'wrap_socket', return_value=mock_wrapped_sock):
                epp.connect()

        self.assertEqual(epp._context.minimum_version, ssl.TLSVersion.TLSv1_2)

    def test_read_empty_chunk(self):
        self.epp._ssl_socket = MagicMock()
        # Mock length to something that decodes to total_bytes > LENGTH_FIELD_SIZE (4)
        # Using format ">I" means big-endian unsigned int. 8 means length 8.
        self.epp._ssl_socket.read.return_value = struct.pack(">I", 8)
        self.epp._ssl_socket.recv.return_value = b''
        result = self.epp._read()
        self.assertIsNone(result)

    def test_read_logging_debug(self):
        self.epp._ssl_socket = MagicMock()
        self.epp._ssl_socket.read.return_value = struct.pack(">I", 8)
        self.epp._ssl_socket.recv.return_value = b'test'
        with self.assertLogs(level='DEBUG') as log:
            result = self.epp._read()
            self.assertEqual(result, b'test')
            self.assertTrue(any("DEBUG:root:Received 4/4 bytes" in msg for msg in log.output))
            self.assertFalse(any("INFO:root:Received" in msg for msg in log.output))

    def test_write_logging_debug(self):
        self.epp._ssl_socket = MagicMock()
        with self.assertLogs(level='DEBUG') as log:
            result = self.epp._write("<xml/>")
            self.assertEqual(result, 8)
            self.assertTrue(any("DEBUG:root:Sent 8 bytes" in msg for msg in log.output))
            self.assertFalse(any("INFO:root:Sent" in msg for msg in log.output))

    @patch('pyepp.epp._create_connection')
    @patch('pyepp.epp.ssl.create_default_context')
    def test_connect_logging_debug(self, mock_ssl, mock_create_conn):
        epp = EppCommunicator('localhost', '700', dry_run=False)
        epp._read = MagicMock(return_value=b'greeting')
        with self.assertLogs(level='DEBUG') as log:
            epp.connect()
            self.assertTrue(any("DEBUG:root:Received greeting from server:\n" in msg for msg in log.output))

    def test_execute_command_masks_passwords_in_debug_logs(self):
        self.epp._write = MagicMock()
        self.epp._read = MagicMock(return_value=b"<domain:pw>respSecret</domain:pw>")
        with self.assertLogs(level='DEBUG') as log:
            result = self.epp._execute_command("<command><pw>reqSecret</pw></command>")
            self.assertEqual(result, b"<domain:pw>respSecret</domain:pw>")
            full_log = "\n".join(log.output)
            self.assertIn("<pw>***</pw>", full_log)
            self.assertIn("<domain:pw>***</domain:pw>", full_log)
            self.assertNotIn("reqSecret", full_log)
            self.assertNotIn("respSecret", full_log)

    def test_read_fragmented_header_and_body(self):
        """Confirm that reading 1-byte chunks for header and body reassembles correctly."""
        self.epp._ssl_socket = MagicMock()
        # Message length = 12 bytes (4 bytes header + 8 bytes payload: b"<xml/>\r\n")
        header_bytes = struct.pack(">I", 12)
        body_bytes = b"<xml/>\r\n"

        # Header delivered in 1-byte chunks
        self.epp._ssl_socket.read.side_effect = [bytes([b]) for b in header_bytes]
        # Body delivered in 1-byte chunks
        self.epp._ssl_socket.recv.side_effect = [bytes([b]) for b in body_bytes]

        result = self.epp._read()
        self.assertEqual(result, body_bytes)

    def test_read_multi_byte_chunks_reassembly(self):
        """Confirm that reading irregular chunk sizes correctly reassembles the body."""
        self.epp._ssl_socket = MagicMock()
        payload = b"A" * 100
        total_length = len(payload) + 4
        self.epp._ssl_socket.read.return_value = struct.pack(">I", total_length)
        # Deliver payload in chunks of 30, 30, 30, 10
        self.epp._ssl_socket.recv.side_effect = [b"A" * 30, b"A" * 30, b"A" * 30, b"A" * 10]

        result = self.epp._read()
        self.assertEqual(result, payload)

    def test_read_exact_zero_bytes(self):
        """_read_exact with 0 bytes returns b'' immediately."""
        self.epp._ssl_socket = MagicMock()
        self.assertEqual(self.epp._read_exact(0), b"")

    def test_read_exact_negative_bytes(self):
        """_read_exact with negative byte count raises EppCommunicatorException."""
        self.epp._ssl_socket = MagicMock()
        with self.assertRaises(EppCommunicatorException) as ctx:
            self.epp._read_exact(-5)
        self.assertIn("Invalid byte count requested: -5", str(ctx.exception))

    def test_read_empty_body(self):
        """Message with total length equal to 4 has 0-byte body and returns b''."""
        self.epp._ssl_socket = MagicMock()
        self.epp._ssl_socket.read.return_value = struct.pack(">I", 4)
        result = self.epp._read()
        self.assertEqual(result, b"")

    def test_read_premature_close_during_header(self):
        """Premature closure after partial header bytes raises EppCommunicatorException."""
        self.epp._ssl_socket = MagicMock()
        self.epp._ssl_socket.read.side_effect = [b"\x00\x00", b""]
        with self.assertRaises(EppCommunicatorException) as ctx:
            self.epp._read()
        self.assertIn("Connection closed prematurely after 2/4 bytes", str(ctx.exception))

    def test_read_premature_close_during_body(self):
        """Premature closure after partial body bytes raises EppCommunicatorException."""
        self.epp._ssl_socket = MagicMock()
        self.epp._ssl_socket.read.return_value = struct.pack(">I", 14)  # 10 bytes body
        self.epp._ssl_socket.recv.side_effect = [b"hello", b""]  # 5 bytes received out of 10
        with self.assertRaises(EppCommunicatorException) as ctx:
            self.epp._read()
        self.assertIn("Connection closed prematurely after 5/10 bytes", str(ctx.exception))

    def test_read_invalid_length_header_too_small(self):
        """Header with length < 4 bytes disconnects and raises EppCommunicatorException."""
        self.epp._ssl_socket = MagicMock()
        self.epp._logged_in = True
        self.epp._ssl_socket.read.return_value = struct.pack(">I", 2)
        with self.assertRaises(EppCommunicatorException) as ctx:
            self.epp._read()
        self.assertIn("Invalid EPP message length header: 2 bytes (minimum is 4 bytes)", str(ctx.exception))
        self.assertFalse(self.epp.is_connected)
        self.assertFalse(self.epp.is_logged_in)

    def test_read_length_header_exceeds_max_message_size(self):
        """Header with length exceeding max_message_size raises EppCommunicatorException (DoS protection)."""
        self.epp._ssl_socket = MagicMock()
        self.epp._ssl_socket.read.return_value = struct.pack(">I", 10 * 1024 * 1024 + 1)
        with self.assertRaises(EppCommunicatorException) as ctx:
            self.epp._read()
        self.assertIn("exceeds maximum allowed size", str(ctx.exception))

    def test_configurable_max_message_size(self):
        """Custom max_message_size can be configured in EppCommunicator."""
        epp = EppCommunicator('localhost', '700', dry_run=False, max_message_size=100)
        epp._ssl_socket = MagicMock()
        epp._ssl_socket.read.return_value = struct.pack(">I", 101)
        with self.assertRaises(EppCommunicatorException) as ctx:
            epp._read()
        self.assertIn("exceeds maximum allowed size (100 bytes)", str(ctx.exception))

    def test_read_socket_timeout(self):
        """Socket timeout during read raises EppCommunicatorException and disconnects."""
        self.epp._ssl_socket = MagicMock()
        self.epp._logged_in = True
        self.epp._ssl_socket.read.side_effect = socket.timeout("timed out")
        with self.assertRaises(EppCommunicatorException) as ctx:
            self.epp._read()
        self.assertIn("Socket timed out while receiving data", str(ctx.exception))
        self.assertFalse(self.epp.is_connected)
        self.assertFalse(self.epp.is_logged_in)

    def test_read_ssl_zero_return_error(self):
        """Clean TLS shutdown (SSLZeroReturnError) before bytes returns None."""
        self.epp._ssl_socket = MagicMock()
        self.epp._ssl_socket.read.side_effect = ssl.SSLZeroReturnError("TLS closed")
        result = self.epp._read()
        self.assertIsNone(result)

    def test_read_ssl_zero_return_error_after_partial(self):
        """SSLZeroReturnError after partial bytes raises EppCommunicatorException."""
        self.epp._ssl_socket = MagicMock()
        self.epp._ssl_socket.read.side_effect = [b"\x00\x00", ssl.SSLZeroReturnError("TLS closed")]
        with self.assertRaises(EppCommunicatorException) as ctx:
            self.epp._read()
        self.assertIn("Connection closed prematurely after 2/4 bytes", str(ctx.exception))

    def test_read_ssl_error(self):
        """SSLError during read raises EppCommunicatorException."""
        self.epp._ssl_socket = MagicMock()
        self.epp._ssl_socket.read.side_effect = ssl.SSLError("bad mac")
        with self.assertRaises(EppCommunicatorException) as ctx:
            self.epp._read()
        self.assertIn("SSL error while receiving data", str(ctx.exception))

    def test_read_os_error(self):
        """OSError / ConnectionResetError raises EppCommunicatorException."""
        self.epp._ssl_socket = MagicMock()
        self.epp._ssl_socket.read.side_effect = OSError("Connection reset by peer")
        with self.assertRaises(EppCommunicatorException) as ctx:
            self.epp._read()
        self.assertIn("Connection error while receiving data", str(ctx.exception))

    def test_read_socket_not_connected(self):
        """Calling _read or _read_exact when _ssl_socket is None raises EppCommunicatorException."""
        self.epp._ssl_socket = None
        with self.assertRaises(EppCommunicatorException) as ctx:
            self.epp._read()
        self.assertIn("Socket connection is not established.", str(ctx.exception))
        with self.assertRaises(EppCommunicatorException) as ctx:
            self.epp._read_exact(4)
        self.assertIn("Socket connection is not established.", str(ctx.exception))

    def test_read_from_socket_neither_read_nor_recv(self):
        """Calling _read_from_socket on an object without read or recv raises EppCommunicatorException."""
        self.epp._ssl_socket = object()
        with self.assertRaises(EppCommunicatorException) as ctx:
            self.epp._read_from_socket(4)
        self.assertIn("Socket has neither read nor recv method.", str(ctx.exception))

    def test_write_socket_not_connected(self):
        """Calling _write when _ssl_socket is None raises EppCommunicatorException."""
        self.epp._ssl_socket = None
        with self.assertRaises(EppCommunicatorException) as ctx:
            self.epp._write("<xml/>")
        self.assertIn("Socket connection is not established.", str(ctx.exception))

    def test_write_socket_timeout(self):
        """Socket timeout during _write raises EppCommunicatorException and disconnects."""
        self.epp._ssl_socket = MagicMock()
        self.epp._logged_in = True
        self.epp._ssl_socket.sendall.side_effect = socket.timeout("write timed out")
        with self.assertRaises(EppCommunicatorException) as ctx:
            self.epp._write("<xml/>")
        self.assertIn("Socket timed out while sending data", str(ctx.exception))
        self.assertFalse(self.epp.is_connected)
        self.assertFalse(self.epp.is_logged_in)

    def test_write_ssl_error(self):
        """SSLError during _write raises EppCommunicatorException."""
        self.epp._ssl_socket = MagicMock()
        self.epp._ssl_socket.sendall.side_effect = ssl.SSLError("SSL write error")
        with self.assertRaises(EppCommunicatorException) as ctx:
            self.epp._write("<xml/>")
        self.assertIn("SSL error while sending data", str(ctx.exception))

    def test_write_os_error(self):
        """OSError during _write raises EppCommunicatorException."""
        self.epp._ssl_socket = MagicMock()
        self.epp._ssl_socket.sendall.side_effect = OSError("Broken pipe")
        with self.assertRaises(EppCommunicatorException) as ctx:
            self.epp._write("<xml/>")
        self.assertIn("Connection error while sending data", str(ctx.exception))


class MaskSensitiveXmlTest(unittest.TestCase):
    def test_mask_passwords_in_string(self):
        xml = "<login><clID>user</clID><pw>secret123</pw><newPW>new456</newPW></login>"
        masked = mask_sensitive_xml(xml)
        self.assertIn("<pw>***</pw>", masked)
        self.assertIn("<newPW>***</newPW>", masked)
        self.assertNotIn("secret123", masked)
        self.assertNotIn("new456", masked)

    def test_mask_domain_and_contact_passwords(self):
        xml = '<authInfo><domain:pw roid="1">domSecret</domain:pw><contact:pw>conSecret</contact:pw></authInfo>'
        masked = mask_sensitive_xml(xml)
        self.assertIn('<domain:pw roid="1">***</domain:pw>', masked)
        self.assertIn("<contact:pw>***</contact:pw>", masked)
        self.assertNotIn("domSecret", masked)
        self.assertNotIn("conSecret", masked)

    def test_mask_passwords_in_bytes(self):
        xml_bytes = b"<domain:pw>byteSecret</domain:pw>"
        masked = mask_sensitive_xml(xml_bytes)
        self.assertEqual(masked, "<domain:pw>***</domain:pw>")
        self.assertNotIn("byteSecret", masked)

    def test_no_sensitive_tags(self):
        xml = "<domain:name>example.com</domain:name>"
        self.assertEqual(mask_sensitive_xml(xml), xml)

    def test_mask_passwords_with_cdata(self):
        xml = "<login><pw><![CDATA[cdataSecret]]></pw></login>"
        masked = mask_sensitive_xml(xml)
        self.assertEqual(masked, "<login><pw>***</pw></login>")
        self.assertNotIn("cdataSecret", masked)

    def test_mask_passwords_multiline_cdata(self):
        xml = "<domain:pw>\n  <![CDATA[\n    multilineSecret\n  ]]>\n</domain:pw>"
        masked = mask_sensitive_xml(xml)
        self.assertEqual(masked, "<domain:pw>***</domain:pw>")
        self.assertNotIn("multilineSecret", masked)

    def test_mask_passwords_with_hyphen_and_dot_namespace_prefixes(self):
        xml = (
            "<secDNS-1.1:pw><![CDATA[secDnsSecret]]></secDNS-1.1:pw>"
            "<registry-ext:pw>regSecret</registry-ext:pw>"
            "<custom.ext:newPW>customSecret</custom.ext:newPW>"
        )
        masked = mask_sensitive_xml(xml)
        self.assertIn("<secDNS-1.1:pw>***</secDNS-1.1:pw>", masked)
        self.assertIn("<registry-ext:pw>***</registry-ext:pw>", masked)
        self.assertIn("<custom.ext:newPW>***</custom.ext:newPW>", masked)
        self.assertNotIn("secDnsSecret", masked)
        self.assertNotIn("regSecret", masked)
        self.assertNotIn("customSecret", masked)

    def test_mask_passwords_with_cdata_containing_closing_tag(self):
        xml = "<pw><![CDATA[first</pw>tailSecret]]></pw>"
        masked = mask_sensitive_xml(xml)
        self.assertEqual(masked, "<pw>***</pw>")
        self.assertNotIn("first", masked)
        self.assertNotIn("tailSecret", masked)

    def test_mask_passwords_with_comment_containing_closing_tag(self):
        xml = "<pw><!-- </pw> -->commentSecret<!-- comment --></pw>"
        masked = mask_sensitive_xml(xml)
        self.assertEqual(masked, "<pw>***</pw>")
        self.assertNotIn("commentSecret", masked)

    def test_mask_passwords_self_closing_tag(self):
        xml = "<domain:create><domain:pw/></domain:create>"
        masked = mask_sensitive_xml(xml)
        self.assertEqual(masked, xml)

    def test_mask_passwords_with_xml_declaration(self):
        xml = '<?xml version="1.0" encoding="UTF-8"?><epp><login><pw>declSecret</pw></login></epp>'
        masked = mask_sensitive_xml(xml)
        self.assertEqual(
            masked,
            '<?xml version="1.0" encoding="UTF-8"?><epp><login><pw>***</pw></login></epp>',
        )
        self.assertNotIn("declSecret", masked)

    def test_mask_passwords_malformed_xml_fails_closed(self):
        xml = "<login><pw>unclosed_secret"
        masked = mask_sensitive_xml(xml)
        self.assertEqual(masked, "<redacted>***</redacted>")
        self.assertNotIn("unclosed_secret", masked)

    def test_find_tag_end(self):
        self.assertEqual(_find_tag_end(b"<pw>", 0, 4), 4)
        self.assertEqual(_find_tag_end(b"<pw roid='1'>", 0, 13), 13)
        self.assertEqual(_find_tag_end(b"<pw", 0, 3), -1)


class EppContextManagerTest(unittest.TestCase):
    """
    Tests for EppCommunicator Pythonic context manager protocol (USE-1)
    and session lifecycle / state tracking.
    """

    def test_context_manager_auto_connect_and_login_success(self):
        """Context manager with credentials auto-connects, logs in, and logs out on exit."""
        epp = EppCommunicator('localhost', '700', user='test_user', password='test_password')

        def fake_connect():
            epp._ssl_socket = MagicMock()
            return b'greeting'

        def fake_login(user, password, extensions=None):
            epp._logged_in = True
            return MagicMock(code=1000)

        epp.connect = MagicMock(side_effect=fake_connect)
        epp.login = MagicMock(side_effect=fake_login)
        epp.logout = MagicMock(return_value=MagicMock())

        with epp as client:
            self.assertIs(client, epp)
            epp.connect.assert_called_once()
            epp.login.assert_called_once_with('test_user', 'test_password', [])
            self.assertTrue(client.is_connected)
            self.assertTrue(client.is_logged_in)

        epp.logout.assert_called_once()
        self.assertFalse(epp.is_logged_in)

    def test_context_manager_with_extensions(self):
        """Context manager forwards configured extensions to login."""
        extensions = ['urn:ietf:params:xml:ns:secDNS-1.1']
        epp = EppCommunicator('localhost', '700', user='u', password='p', extensions=extensions)
        self.assertEqual(epp.extensions, extensions)

        epp.connect = MagicMock(side_effect=lambda: setattr(epp, '_ssl_socket', MagicMock()))
        epp.login = MagicMock(side_effect=lambda *a, **k: setattr(epp, '_logged_in', True))
        epp.logout = MagicMock()

        with epp:
            epp.login.assert_called_once_with('u', 'p', extensions)

        epp.logout.assert_called_once()

    def test_context_manager_no_credentials_only_connects(self):
        """Context manager without credentials connects but does not auto-login, disconnects on exit."""
        epp = EppCommunicator('localhost', '700')
        epp.connect = MagicMock(side_effect=lambda: setattr(epp, '_ssl_socket', MagicMock()))
        epp.login = MagicMock()
        epp.logout = MagicMock()
        epp.disconnect = MagicMock()

        with epp as client:
            self.assertIs(client, epp)
            epp.connect.assert_called_once()
            epp.login.assert_not_called()
            self.assertTrue(epp.is_connected)
            self.assertFalse(epp.is_logged_in)

        epp.logout.assert_not_called()
        epp.disconnect.assert_called_once()

    def test_context_manager_manual_login_inside_block(self):
        """Manual login inside block marks is_logged_in and triggers logout on exit."""
        epp = EppCommunicator('localhost', '700')
        epp.connect = MagicMock(return_value=b'greeting')
        epp.logout = MagicMock()
        epp.execute = MagicMock(return_value=MagicMock(code=1000, message='OK'))
        epp._ssl_socket = MagicMock()

        with epp:
            self.assertFalse(epp.is_logged_in)
            epp.login('manual_user', 'manual_pass')
            self.assertTrue(epp.is_logged_in)

        epp.logout.assert_called_once()

    def test_context_manager_exception_in_block_propagates_and_cleans_up(self):
        """Exception raised within context block propagates and still triggers logout and disconnect."""
        epp = EppCommunicator('localhost', '700', user='u', password='p')
        epp.connect = MagicMock(return_value=b'greeting')
        epp.login = MagicMock(return_value=MagicMock(code=1000))
        epp.logout = MagicMock()
        epp._ssl_socket = MagicMock()
        # Simulate logged in
        epp._logged_in = True

        with self.assertRaises(RuntimeError) as ctx:
            with epp:
                raise RuntimeError("Custom failure inside context")

        self.assertEqual(str(ctx.exception), "Custom failure inside context")
        epp.logout.assert_called_once()

    def test_context_manager_logout_failure_does_not_mask_block_exception(self):
        """Logout error during context exit cleanup is logged at debug and does not mask original error."""
        epp = EppCommunicator('localhost', '700', user='u', password='p')
        epp.connect = MagicMock(return_value=b'greeting')
        epp.login = MagicMock(return_value=MagicMock(code=1000))
        logout_err = EppCommunicatorException("Logout network error")
        epp.logout = MagicMock(side_effect=logout_err)
        epp._ssl_socket = MagicMock()
        epp._logged_in = True

        with self.assertLogs(level='DEBUG') as log:
            with self.assertRaises(ValueError) as ctx:
                with epp:
                    raise ValueError("Original business error")

        self.assertEqual(str(ctx.exception), "Original business error")
        self.assertIs(epp.last_logout_error, logout_err)
        self.assertTrue(
            any("Error during EppCommunicator context exit cleanup while handling exception" in msg for msg in log.output)
        )

    def test_context_manager_logout_failure_normal_exit_logs_warning_and_records_state(self):
        """Logout failure on normal context exit logs at WARNING level and records last_logout_error."""
        epp = EppCommunicator('localhost', '700', user='u', password='p')
        epp.connect = MagicMock(return_value=b'greeting')
        epp.login = MagicMock(return_value=MagicMock(code=1000))
        logout_err = EppCommunicatorException("Clean logout timeout from server")
        epp.logout = MagicMock(side_effect=logout_err)
        epp._ssl_socket = MagicMock()
        epp._logged_in = True

        with self.assertLogs(level='WARNING') as log:
            with epp:
                pass  # block finishes normally

        self.assertIs(epp.last_logout_error, logout_err)
        self.assertTrue(
            any("Logout failed during context exit cleanup: Clean logout timeout from server" in msg
                for msg in log.output)
        )

    def test_context_manager_logout_returned_error_code_logs_warning_and_records_state(self):
        """Logout returning an unsuccessful result code (e.g. 2400) is converted to error, logged, and recorded."""
        epp = EppCommunicator('localhost', '700', user='u', password='p')
        epp.connect = MagicMock(return_value=b'greeting')
        epp.login = MagicMock(return_value=MagicMock(code=1000))
        epp._ssl_socket = MagicMock()
        epp._logged_in = True

        logout_result = EppResultData(
            code=2400,
            message="Command failed",
            reason="Session busy",
            raw_response="<raw/>",
            client_transaction_id=None,
            server_transaction_id=None,
            repository_object_id=None,
            result_data=None,
        )
        epp.logout = MagicMock(return_value=logout_result)

        with self.assertLogs(level='WARNING') as log:
            with epp:
                pass  # block finishes normally

        self.assertIsInstance(epp.last_logout_error, EppCommunicatorException)
        self.assertIn("Logout failed with code 2400: Command failed - Session busy", str(epp.last_logout_error))
        self.assertTrue(
            any("Logout failed during context exit cleanup: Logout failed with code 2400" in msg
                for msg in log.output)
        )

    def test_context_manager_logout_returned_error_code_does_not_mask_block_exception(self):
        """Logout returning an error code during exception exit is logged at DEBUG and does not mask original error."""
        epp = EppCommunicator('localhost', '700', user='u', password='p')
        epp.connect = MagicMock(return_value=b'greeting')
        epp.login = MagicMock(return_value=MagicMock(code=1000))
        epp._ssl_socket = MagicMock()
        epp._logged_in = True

        logout_result = EppResultData(
            code=2002,
            message="Command use error",
            reason=None,
            raw_response="<raw/>",
            client_transaction_id=None,
            server_transaction_id=None,
            repository_object_id=None,
            result_data=None,
        )
        epp.logout = MagicMock(return_value=logout_result)

        with self.assertLogs(level='DEBUG') as log:
            with self.assertRaises(ValueError) as ctx:
                with epp:
                    raise ValueError("Original business failure")

        self.assertEqual(str(ctx.exception), "Original business failure")
        self.assertIsInstance(epp.last_logout_error, EppCommunicatorException)
        self.assertIn("Logout failed with code 2002: Command use error", str(epp.last_logout_error))
        self.assertTrue(
            any("Error during EppCommunicator context exit cleanup while handling exception" in msg
                for msg in log.output)
        )

    def test_context_manager_logout_success_codes_leave_last_error_none(self):
        """Logout returning success codes (1500 or 1000) leaves last_logout_error as None."""
        for success_code in (1500, 1000):
            epp = EppCommunicator('localhost', '700', user='u', password='p')
            epp.connect = MagicMock(return_value=b'greeting')
            epp.login = MagicMock(return_value=MagicMock(code=1000))
            epp._ssl_socket = MagicMock()
            epp._logged_in = True

            epp.logout = MagicMock(
                return_value=EppResultData(
                    code=success_code,
                    message="Success",
                    reason=None,
                    raw_response="<raw/>",
                    client_transaction_id=None,
                    server_transaction_id=None,
                    repository_object_id=None,
                    result_data=None,
                )
            )

            with epp:
                pass

            self.assertIsNone(epp.last_logout_error)

    def test_last_logout_error_reset_on_enter(self):
        """Entering a new context resets last_logout_error to None."""
        epp = EppCommunicator('localhost', '700', dry_run=True, user='u', password='p')
        epp._last_logout_error = RuntimeError("Old error")
        self.assertIsNotNone(epp.last_logout_error)
        with epp:
            self.assertIsNone(epp.last_logout_error)
        self.assertIsNone(epp.last_logout_error)

    def test_context_manager_login_failure_in_enter_disconnects_socket(self):
        """If login fails during __enter__, socket is immediately closed to prevent descriptor leak."""
        epp = EppCommunicator('localhost', '700', user='u', password='bad_pass')
        epp.connect = MagicMock(side_effect=lambda: setattr(epp, '_ssl_socket', MagicMock()))
        epp.login = MagicMock(side_effect=EppCommunicatorException("Auth error 2200"))
        epp.disconnect = MagicMock()

        with self.assertRaises(EppCommunicatorException) as ctx:
            with epp:
                pass

        self.assertIn("Auth error 2200", str(ctx.exception))
        epp.connect.assert_called_once()
        epp.disconnect.assert_called_once()

    def test_context_manager_connect_failure_in_enter(self):
        """If connect fails in __enter__, exception propagates cleanly."""
        epp = EppCommunicator('localhost', '700')
        epp.connect = MagicMock(side_effect=EppCommunicatorException("Connection refused"))

        with self.assertRaises(EppCommunicatorException) as ctx:
            with epp:
                pass

        self.assertIn("Connection refused", str(ctx.exception))

    def test_context_manager_already_connected_does_not_reconnect(self):
        """If communicator is already connected, __enter__ skips reconnect."""
        epp = EppCommunicator('localhost', '700', user='u', password='p')
        epp._ssl_socket = MagicMock()  # makes is_connected True
        epp.connect = MagicMock()
        epp.login = MagicMock(return_value=MagicMock(code=1000))
        epp.logout = MagicMock()

        with epp:
            epp.connect.assert_not_called()
            epp.login.assert_called_once()

    def test_context_manager_explicit_logout_inside_block(self):
        """Calling logout explicitly inside block resets is_logged_in and avoids double-logout on exit."""
        epp = EppCommunicator('localhost', '700', user='u', password='p')
        epp.connect = MagicMock(return_value=b'greeting')
        epp.login = MagicMock(side_effect=lambda *a, **k: setattr(epp, '_logged_in', True))
        epp.logout = MagicMock(side_effect=lambda: setattr(epp, '_logged_in', False))
        epp._ssl_socket = MagicMock()

        with epp:
            self.assertTrue(epp.is_logged_in)
            epp.logout()
            self.assertFalse(epp.is_logged_in)

        # logout called once manually, NOT a second time on exit
        self.assertEqual(epp.logout.call_count, 1)

    def test_context_manager_dry_run_full_cycle(self):
        """Context manager with dry_run=True connects, logs in, executes, and cleans up offline."""
        epp = EppCommunicator('localhost', '700', dry_run=True, user='dry_user', password='dry_password')
        with epp as client:
            self.assertTrue(client.is_connected)
            self.assertTrue(client.is_logged_in)
            res = client.execute("<xml><command><clTRID>ABC</clTRID></command></xml>")
            self.assertTrue(res.dry_run)
            self.assertEqual(res.code, 1000)

        self.assertFalse(epp.is_connected)
        self.assertFalse(epp.is_logged_in)

    def test_context_manager_reusable(self):
        """EppCommunicator instance can be reused across multiple with statements."""
        epp = EppCommunicator('localhost', '700', dry_run=True, user='u', password='p')
        with epp:
            self.assertTrue(epp.is_logged_in)
        self.assertFalse(epp.is_logged_in)

        with epp:
            self.assertTrue(epp.is_logged_in)
        self.assertFalse(epp.is_logged_in)

    def test_repr_masks_password(self):
        """__repr__ must expose server, port, user, but NEVER secret password or keys."""
        epp = EppCommunicator(
            'registry.example.com',
            '700',
            user='admin_user',
            password='super_secret_password',
            client_cert='cert.pem',
            client_key='key.pem',
            dry_run=False,
        )
        repr_str = repr(epp)
        self.assertNotIn('super_secret_password', repr_str)
        self.assertIn('registry.example.com', repr_str)
        self.assertIn('admin_user', repr_str)
        self.assertIn('logged_in=False', repr_str)
        self.assertIn('dry_run=False', repr_str)

    def test_login_execute_exception_resets_logged_in(self):
        """If execute() throws an unexpected exception during login(), _logged_in remains False."""
        epp = EppCommunicator('localhost', '700')
        epp.execute = MagicMock(side_effect=EppCommunicatorException("Connection aborted"))

        with self.assertRaises(EppCommunicatorException):
            epp.login('user', 'pass')

        self.assertFalse(epp.is_logged_in)

    def test_login_failure_resets_logged_in(self):
        """Login returning non-success result code sets _logged_in to False and raises generic error."""
        epp = EppCommunicator('localhost', '700')
        mock_result = MagicMock()
        mock_result.code = 2400
        mock_result.message = "Command failed"
        mock_result.reason = "Internal error"
        epp.execute = MagicMock(return_value=mock_result)

        with self.assertRaises(EppCommunicatorException) as ctx:
            epp.login('user', 'pass')

        self.assertIn("Command failed", str(ctx.exception))
        self.assertIn("Code: 2400", str(ctx.exception))
        self.assertFalse(epp.is_logged_in)

    def test_login_authentication_error_resets_logged_in(self):
        """Login returning AUTHENTICATION_ERROR (2200) or AUTHENTICATION_ERROR_CLOSING_CONNECTION (2501) raises friendly auth message with reason if present."""
        for auth_code in (2200, 2501):
            # Test with reason provided
            epp = EppCommunicator('localhost', '700')
            mock_result = MagicMock()
            mock_result.code = auth_code
            mock_result.message = "Authentication error"
            mock_result.reason = "Bad credentials"
            epp.execute = MagicMock(return_value=mock_result)

            with self.assertRaises(EppCommunicatorException) as ctx:
                epp.login('user', 'pass')

            self.assertIn("Incorrect user name or password. Please try again! - Reason: Bad credentials", str(ctx.exception))
            self.assertFalse(epp.is_logged_in)

            # Test without reason
            epp2 = EppCommunicator('localhost', '700')
            mock_result_no_reason = MagicMock()
            mock_result_no_reason.code = auth_code
            mock_result_no_reason.message = "Authentication error"
            mock_result_no_reason.reason = None
            epp2.execute = MagicMock(return_value=mock_result_no_reason)

            with self.assertRaises(EppCommunicatorException) as ctx2:
                epp2.login('user', 'pass')

            self.assertEqual("Incorrect user name or password. Please try again!", str(ctx2.exception))
            self.assertFalse(epp2.is_logged_in)

    def test_login_parameter_range_error_resets_logged_in(self):
        """Login returning PARAMETER_RANGE_ERROR sets _logged_in to False and raises generic error."""
        epp = EppCommunicator('localhost', '700')
        mock_result = MagicMock()
        mock_result.code = 2004
        mock_result.message = "Parameter range error"
        mock_result.reason = "Invalid"
        epp.execute = MagicMock(return_value=mock_result)

        with self.assertRaises(EppCommunicatorException) as ctx:
            epp.login('user', 'pass')

        self.assertIn("Code: 2004", str(ctx.exception))
        self.assertIn("Parameter range error", str(ctx.exception))
        self.assertFalse(epp.is_logged_in)

    def test_properties_state_flow(self):
        """Verify user, extensions, is_connected, and is_logged_in properties."""
        epp = EppCommunicator('localhost', '700', user='my_user')
        self.assertEqual(epp.user, 'my_user')
        self.assertEqual(epp.extensions, [])
        self.assertFalse(epp.is_connected)
        self.assertFalse(epp.is_logged_in)

        # After connecting in dry run
        epp._dry_run = True
        epp.connect()
        self.assertTrue(epp.is_connected)
        self.assertFalse(epp.is_logged_in)

        # After disconnecting
        epp.disconnect()
        self.assertFalse(epp.is_connected)
        self.assertFalse(epp.is_logged_in)

    def test_context_reuse_after_switching_credentials(self):
        """When manual login switches credentials, subsequent context entry uses the new pair."""
        epp = EppCommunicator('localhost', '700', user='userA', password='passA')
        epp.execute = MagicMock(return_value=MagicMock(code=1000, message='OK'))
        epp._ssl_socket = MagicMock()

        # Switch credentials via manual login
        epp.login('userB', 'passB')
        self.assertEqual(epp.user, 'userB')
        self.assertEqual(epp._password, 'passB')

        # Teardown connection
        epp.disconnect()
        self.assertFalse(epp.is_connected)
        self.assertFalse(epp.is_logged_in)

        # Context entry should now auto-login with userB and passB
        epp.connect = MagicMock(side_effect=lambda: setattr(epp, '_ssl_socket', MagicMock()))
        epp.login = MagicMock(side_effect=lambda *a, **k: setattr(epp, '_logged_in', True))
        epp.logout = MagicMock()

        with epp:
            epp.login.assert_called_once_with('userB', 'passB', [])

    def test_login_failure_does_not_corrupt_cached_credentials(self):
        """Failed login does not overwrite existing cached credentials."""
        epp = EppCommunicator('localhost', '700', user='userA', password='passA')
        mock_result = MagicMock()
        mock_result.code = 2200
        mock_result.message = "Auth failed"
        mock_result.reason = "Bad credentials"
        epp.execute = MagicMock(return_value=mock_result)

        with self.assertRaises(EppCommunicatorException):
            epp.login('userC', 'badPass')

        # Credentials must remain userA / passA
        self.assertEqual(epp.user, 'userA')
        self.assertEqual(epp._password, 'passA')

    def test_dry_run_login_masks_both_passwords(self):
        epp = EppCommunicator('localhost', '700', dry_run=True, user='stored', password='storedPass')
        result = epp.login('user', 'oldSecret', extensions=['urn:sim'], new_password='newSecret')
        self.assertTrue(epp.is_logged_in)
        self.assertEqual((epp.user, epp._password, epp._extensions), ('stored', 'storedPass', []))
        self.assertIn('<pw>***</pw>', result.raw_response)
        self.assertIn('<newPW>***</newPW>', result.raw_response)
        for output in (str(result), str(result.to_dict()), str(result.parsed_xml)):
            self.assertNotIn('oldSecret', output)
            self.assertNotIn('newSecret', output)

    def test_dry_run_masks_passwords_without_a_login_envelope(self):
        epp = EppCommunicator('localhost', '700', dry_run=True)
        for xml in ('<login><pw>OldSecret1</pw><newPW>NewSecret1</newPW></login>',
                    '<command><pw>OldSecret1</pw><newPW>NewSecret1'):
            with self.subTest(xml=xml):
                result = epp.execute(xml)
                self.assertIn('***', result.raw_response)
                self.assertNotIn('Secret1', str(result.to_dict()))
                self.assertNotIn('Secret1', str(result.parsed_xml))

    def test_login_previews_and_logs_hide_passwords(self):
        epp = EppCommunicator('localhost', '700', dry_run=True)
        inputs = [
            '<command><pw>OldSecret1</pw></command>',
            '<pw>OldSecret1</pw>',
            '<login><pw><![CDATA[first</pw>tailSecret',
            '<login><newPW><!-- </newPW>tailSecret',
            '<authInfo><pw>AuthSecret1</pw></authInfo><pw>OldSecret1</pw>',
            '<login><authInfo><pw>OldSecret1</pw></authInfo></login>',
        ]
        for prefix in ('a·b', 'a\u0301'):
            inputs.append(
                f'<{prefix}:login xmlns:{prefix}="urn:ietf:params:xml:ns:epp-1.0">'
                f'<{prefix}:pw>OldSecret1</{prefix}:pw>'
                f'<{prefix}:newPW>NewSecret1</{prefix}:newPW></{prefix}:login>'
            )
        for xml in inputs:
            with self.subTest(xml=xml), self.assertLogs(level="DEBUG") as logs:
                result = epp.execute(xml)
                self.assertIn('***', result.raw_response)
                for output in (result.raw_response, result.to_dict(), result.parsed_xml, logs.output):
                    self.assertNotIn('Secret', str(output))

    def test_dry_run_keeps_auth_info_in_non_login_preview(self):
        epp = EppCommunicator('localhost', '700', dry_run=True)
        xml = '<authInfo><domain:pw>AuthSecret1</domain:pw></authInfo>'
        with self.assertLogs(level="DEBUG") as logs:
            result = epp.execute(xml)
        self.assertEqual(xml, result.raw_response)
        self.assertNotIn('AuthSecret1', str(logs.output))

    def test_xml_declaration_prefix_preserves_only_non_login_preview(self):
        epp = EppCommunicator("localhost", "700", dry_run=True)
        for prefix in ("", "\ufeff", "\n", "\ufeff\n"):
            for tag in ("login", "authInfo"):
                with self.subTest(prefix=prefix, tag=tag):
                    xml = (prefix + '<?xml version="1.0" encoding="UTF-8"?>'
                           f'<{tag}><pw>OldSecret1</pw></{tag}>')
                    masked = xml.replace("OldSecret1", "***")
                    self.assertEqual(mask_sensitive_xml(xml), masked)
                    self.assertEqual(epp.execute(xml).raw_response, xml if tag == "authInfo" else masked)

    def test_dtd_entity_secrets_are_redacted_before_expansion(self):
        epp = EppCommunicator("localhost", "700", dry_run=True)
        for entity, body in (("OldSecret1", "<pw>&s;</pw>"), ("<pw>OldSecret1</pw>", "&s;")):
            with self.subTest(entity=entity), self.assertLogs(level="DEBUG") as logs:
                xml = ('<?xml version="1.0"?>'
                       f'<!DOCTYPE login [<!ENTITY s "{entity}">]><login>{body}</login>')
                result = epp.execute(xml)
                self.assertEqual(result.raw_response, "<redacted>***</redacted>")
                self.assertNotIn("OldSecret1", str(logs.output))
                self.assertNotIn("OldSecret1", mask_sensitive_xml(xml))

    def test_rotation_parse_failure_disconnects_before_reentry(self):
        epp = EppCommunicator('localhost', '700', user='user', password='original')
        epp.greeting = b'greeting'
        sock = epp._ssl_socket = MagicMock()
        with patch.object(epp, 'execute', side_effect=ValueError('malformed reply')):
            with self.assertLogs('pyepp.rotation'), self.assertRaisesRegex(ValueError, 'malformed reply'):
                epp.login('user', 'original', new_password='proposed')
        sock.close.assert_called_once()
        self.assertTrue(epp.rotation_uncertain)
        self.assertFalse(epp.is_connected)
        self.assertFalse(epp.is_logged_in)
        with patch.object(epp, 'connect') as connect, patch.object(epp, 'login') as login:
            with epp:
                connect.assert_called_once()
                login.assert_called_once_with('user', 'original', [])

    def test_login_rejects_invalid_new_password_before_execution(self):
        epp = EppCommunicator('localhost', '700', user='user', password='original')
        with patch.object(epp, 'execute') as execute:
            for value in ('', '  ', '\t', ' abcdef', 'abcdef ', 'abc  def', 'abc\tdef', 'abc\ndef',
                          'short', '12345678901234567', 'valid\x0b123', 'valid\x00123',
                          'valid\ud800123', 'valid\ufffe123', 'valid\uffff123'):
                with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'new_password'):
                    epp.login('user', 'original', new_password=value)
            execute.assert_not_called()
        self.assertEqual(epp._password, 'original')
        self.assertFalse(epp.rotation_uncertain)

    def test_interrupted_rotation_warns_disconnects_and_reauthenticates(self):
        epp = EppCommunicator('localhost', '700', user='user', password='original')
        epp.greeting = b'greeting'
        sock = epp._ssl_socket = MagicMock()
        with patch.object(epp, '_write'), patch.object(epp, '_read', side_effect=KeyboardInterrupt):
            with self.assertLogs(level='WARNING') as logs, self.assertRaises(KeyboardInterrupt):
                epp.login('user', 'original', new_password='proposed')

        self.assertIn('<newPW>', logs.output[0])
        self.assertNotIn('proposed', logs.output[0])
        sock.close.assert_called_once()
        self.assertFalse(epp.is_connected)
        self.assertFalse(epp.is_logged_in)
        with patch.object(epp, 'connect') as connect, patch.object(epp, 'login') as login:
            with epp:
                connect.assert_called_once()
                login.assert_called_once_with('user', 'original', [])

    def test_login_with_new_password_caches_rotated_password(self):
        """Successful login with new_password caches the rotated password for re-authentication."""
        epp = EppCommunicator('localhost', '700', user='userA', password='passA')
        epp.execute = MagicMock(return_value=MagicMock(code=1000, message='OK'))
        epp._ssl_socket = MagicMock()

        # Rotate the password as part of login (RFC 5730 §2.9.1.1)
        epp.login('userA', 'passA', new_password='newPass')
        # The server now expects the new password, so it must be cached
        self.assertEqual(epp._password, 'newPass')

        # After a disconnect, context re-entry must re-authenticate with the rotated password
        epp.disconnect()
        epp.connect = MagicMock(
            side_effect=lambda: setattr(epp, '_ssl_socket', MagicMock())
        )
        epp.login = MagicMock(
            side_effect=lambda *a, **k: setattr(epp, '_logged_in', True)
        )
        epp.logout = MagicMock()

        with epp:
            epp.login.assert_called_once_with('userA', 'newPass', [])

    def test_login_with_new_password_failure_keeps_cached_password(self):
        """Failed login with new_password does not overwrite cached credentials."""
        epp = EppCommunicator('localhost', '700', user='userA', password='passA')
        mock_result = MagicMock()
        mock_result.code = 2200
        mock_result.message = "Auth failed"
        mock_result.reason = "Bad credentials"
        epp.execute = MagicMock(return_value=mock_result)

        with self.assertRaises(EppCommunicatorException):
            epp.login('userA', 'wrongPass', new_password='newPass')

        # Credentials must remain userA / passA; the rotation never took effect
        self.assertEqual(epp.user, 'userA')
        self.assertEqual(epp._password, 'passA')
        self.assertFalse(epp.is_logged_in)

    def test_login_with_new_password_warns_when_response_lost(self):
        """A lost reply during <newPW> login warns that the rotation state is unknown."""
        epp = EppCommunicator('localhost', '700', user='userA', password='passA')
        epp.greeting = b"greeting"
        epp.execute = MagicMock(
            side_effect=EppCommunicatorException("Socket connection timed out")
        )

        with self.assertLogs(level="WARNING") as cm:
            with self.assertRaises(EppCommunicatorException):
                epp.login('userA', 'passA', new_password='newPass')

        self.assertTrue(any("<newPW>" in msg for msg in cm.output))
        # Cached credentials stay untouched and the session is not logged in
        self.assertEqual(epp._password, 'passA')
        self.assertFalse(epp.is_logged_in)

    def test_login_with_new_password_no_warning_before_connect(self):
        """No 'rotation state unknown' warning when login() runs before connect() (nothing was sent)."""
        epp = EppCommunicator('localhost', '700', user='userA', password='passA')
        with self.assertNoLogs(level="WARNING"):
            with self.assertRaises(EppCommunicatorException):
                epp.login('userA', 'passA', new_password='newPass')

        self.assertEqual(epp._password, 'passA')
        self.assertFalse(epp.is_logged_in)

    def test_login_with_new_password_no_warning_on_definite_rejection(self):
        """A definite rejection (2200) of a <newPW> login must NOT warn about unknown state."""
        epp = EppCommunicator('localhost', '700', user='userA', password='passA')
        mock_result = MagicMock()
        mock_result.code = 2200
        mock_result.message = "Authentication failed"
        mock_result.reason = None
        epp.execute = MagicMock(return_value=mock_result)

        with self.assertNoLogs(level="WARNING"):
            with self.assertRaises(EppCommunicatorException):
                epp.login('userA', 'wrongPass', new_password='newPass')

        self.assertEqual(epp._password, 'passA')
        self.assertFalse(epp.is_logged_in)

    def test_enter_keyboard_interrupt_during_login_disconnects_socket(self):
        """KeyboardInterrupt during auto-login in __enter__ closes socket and re-raises."""
        epp = EppCommunicator('localhost', '700', user='u', password='p')
        epp.connect = MagicMock(side_effect=lambda: setattr(epp, '_ssl_socket', MagicMock()))
        epp.login = MagicMock(side_effect=KeyboardInterrupt())
        epp.disconnect = MagicMock()

        with self.assertRaises(KeyboardInterrupt):
            with epp:
                pass

        epp.connect.assert_called_once()
        epp.disconnect.assert_called_once()

    def test_enter_system_exit_during_connect_disconnects(self):
        """SystemExit during connect in __enter__ triggers disconnect and re-raises."""
        epp = EppCommunicator('localhost', '700')
        epp.connect = MagicMock(side_effect=SystemExit(1))
        epp.disconnect = MagicMock()

        with self.assertRaises(SystemExit):
            with epp:
                pass

        epp.disconnect.assert_called_once()

    @patch('pyepp.epp._create_connection')
    def test_connect_base_exception_disconnects(self, mock_create_conn):
        """BaseException (e.g. KeyboardInterrupt) during connect() calls disconnect() and re-raises."""
        epp = EppCommunicator('localhost', '700')
        mock_create_conn.side_effect = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            epp.connect()
        self.assertIsNone(epp._socket)
        self.assertIsNone(epp._ssl_socket)

    @patch("pyepp.epp.socket.getaddrinfo")
    @patch("pyepp.epp.socket.socket")
    def test_create_connection_interrupt_during_connect_closes_candidate_socket(
        self, mock_socket_cls, mock_getaddrinfo
    ):
        """KeyboardInterrupt during candidate sock.connect() closes the candidate socket to avoid FD leaks."""
        from pyepp.epp import _create_connection  # pylint: disable=import-outside-toplevel

        mock_getaddrinfo.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 700))
        ]
        mock_sock = MagicMock()
        mock_sock.connect.side_effect = KeyboardInterrupt()
        mock_socket_cls.return_value = mock_sock

        with self.assertRaises(KeyboardInterrupt):
            _create_connection(("127.0.0.1", 700), timeout=10.0)

        mock_sock.close.assert_called_once()

    @patch("pyepp.epp.socket.getaddrinfo")
    @patch("pyepp.epp.socket.socket")
    def test_create_connection_interrupt_before_socket_allocation(
        self, mock_socket_cls, mock_getaddrinfo
    ):
        """KeyboardInterrupt before candidate socket is allocated re-raises cleanly."""
        from pyepp.epp import _create_connection  # pylint: disable=import-outside-toplevel

        mock_getaddrinfo.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 700))
        ]
        mock_socket_cls.side_effect = KeyboardInterrupt()

        with self.assertRaises(KeyboardInterrupt):
            _create_connection(("127.0.0.1", 700), timeout=10.0)

    @patch("pyepp.epp.socket.getaddrinfo")
    @patch("pyepp.epp.socket.socket")
    def test_create_connection_oserror_before_socket_allocation(
        self, mock_socket_cls, mock_getaddrinfo
    ):
        """OSError during socket allocation (sock is None) records error and tries next candidate."""
        from pyepp.epp import _create_connection  # pylint: disable=import-outside-toplevel

        mock_getaddrinfo.return_value = [
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", 700, 0, 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 700)),
        ]
        mock_sock2 = MagicMock()
        mock_socket_cls.side_effect = [OSError("Address family not supported"), mock_sock2]

        result = _create_connection(("localhost", 700), timeout=5.0)
        self.assertEqual(result, mock_sock2)

    @patch("pyepp.epp.socket.getaddrinfo")
    @patch("pyepp.epp.socket.socket")
    def test_create_connection_fallback_to_second_address_on_oserror(
        self, mock_socket_cls, mock_getaddrinfo
    ):
        """If first address fails with OSError, candidate socket is closed and second address succeeds."""
        from pyepp.epp import _create_connection  # pylint: disable=import-outside-toplevel

        mock_getaddrinfo.return_value = [
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", 700, 0, 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 700)),
        ]
        mock_sock1 = MagicMock()
        mock_sock1.connect.side_effect = OSError("IPv6 network unreachable")
        mock_sock2 = MagicMock()

        mock_socket_cls.side_effect = [mock_sock1, mock_sock2]

        result = _create_connection(("localhost", 700), timeout=5.0)

        mock_sock1.close.assert_called_once()
        mock_sock2.settimeout.assert_called_once_with(5.0)
        self.assertEqual(result, mock_sock2)

    @patch("pyepp.epp.socket.getaddrinfo")
    @patch("pyepp.epp.socket.socket")
    def test_create_connection_all_addresses_fail_raises_last_oserror(
        self, mock_socket_cls, mock_getaddrinfo
    ):
        """When all address candidates fail with OSError, last OSError is raised and sockets closed."""
        from pyepp.epp import _create_connection  # pylint: disable=import-outside-toplevel

        mock_getaddrinfo.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 700))
        ]
        mock_sock = MagicMock()
        mock_sock.connect.side_effect = OSError("Connection refused")
        mock_socket_cls.return_value = mock_sock

        with self.assertRaises(OSError) as ctx:
            _create_connection(("127.0.0.1", 700), timeout=10.0)

        self.assertIn("Connection refused", str(ctx.exception))
        mock_sock.close.assert_called_once()

    @patch("pyepp.epp.socket.getaddrinfo")
    def test_create_connection_empty_getaddrinfo_raises_oserror(self, mock_getaddrinfo):
        """Empty address list from getaddrinfo raises OSError."""
        from pyepp.epp import _create_connection  # pylint: disable=import-outside-toplevel

        mock_getaddrinfo.return_value = []
        with self.assertRaises(OSError) as ctx:
            _create_connection(("nonexistent.host", 700), timeout=10.0)
        self.assertIn("empty address list", str(ctx.exception))

    @patch("pyepp.epp.ssl.create_default_context")
    @patch("pyepp.epp._create_connection")
    def test_connect_base_exception_after_socket_allocation_closes_socket(
        self, mock_create_conn, mock_ssl
    ):
        """BaseException during wrap_socket after socket allocation triggers disconnect and closes socket."""
        epp = EppCommunicator("localhost", "700")
        mock_sock = MagicMock()
        mock_create_conn.return_value = mock_sock

        mock_ctx = MagicMock()
        mock_ctx.wrap_socket.side_effect = KeyboardInterrupt()
        mock_ssl.return_value = mock_ctx

        with self.assertRaises(KeyboardInterrupt):
            epp.connect()

        self.assertIsNone(epp._socket)
        mock_sock.close.assert_called_once()

    def test_eof_during_execute_command_disconnects_and_allows_clean_context_entry(self):
        """EOF during _execute_command disconnects session so subsequent context entry reconnects and re-authenticates."""
        epp = EppCommunicator('localhost', '700', user='userA', password='passA')
        epp._ssl_socket = MagicMock()
        epp.greeting = b'greeting'
        epp._logged_in = True
        self.assertTrue(epp.is_connected)
        self.assertTrue(epp.is_logged_in)

        # Simulate EOF: write succeeds, read returns None
        epp._write = MagicMock()
        epp._read = MagicMock(return_value=None)

        with self.assertRaises(EppCommunicatorException) as ctx:
            epp._execute_command("<check/>")

        self.assertIn("Cannot connect to server. Please re-login!", str(ctx.exception))
        self.assertFalse(epp.is_connected)
        self.assertFalse(epp.is_logged_in)

        # Now entering with epp: must reconnect and re-authenticate instead of skipping
        epp.connect = MagicMock(side_effect=lambda: setattr(epp, '_ssl_socket', MagicMock()))
        epp.login = MagicMock(side_effect=lambda *a, **k: setattr(epp, '_logged_in', True))
        epp.logout = MagicMock()

        with epp as client:
            epp.connect.assert_called_once()
            epp.login.assert_called_once_with('userA', 'passA', [])
            self.assertTrue(client.is_connected)
            self.assertTrue(client.is_logged_in)

    def test_execute_server_closing_connection_codes_disconnects(self):
        """Server codes 2500, 2501, 2502 trigger disconnect to keep local state synchronized."""
        for code in (2500, 2501, 2502):
            epp = EppCommunicator('localhost', '700')
            epp._ssl_socket = MagicMock()
            epp._socket = MagicMock()
            epp.greeting = b'greeting'
            epp._logged_in = True

            xml_resp = (
                f'<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
                f'<response><result code="{code}"><msg>Closing</msg></result>'
                f'<trID><clTRID>ABC</clTRID><svTRID>XYZ</svTRID></trID>'
                f'</response></epp>'
            )
            epp._execute_command = MagicMock(return_value=xml_resp.encode('utf-8'))

            res = epp.execute("<command/>")
            self.assertEqual(res.code, code)
            self.assertFalse(epp.is_connected)
            self.assertFalse(epp.is_logged_in)

    @patch('pyepp.epp._create_connection')
    @patch('pyepp.epp.ssl.create_default_context')
    def test_connect_peer_closes_before_greeting_rejects_and_disconnects(self, mock_ssl, mock_sock):
        """If peer closes before sending greeting, connect() rejects missing greeting and disconnects."""
        epp = EppCommunicator('localhost', '700')
        mock_ctx = MagicMock()
        mock_ssl.return_value = mock_ctx
        mock_wrapped_sock = MagicMock()
        mock_ctx.wrap_socket.return_value = mock_wrapped_sock
        # Peer closes connection before sending greeting
        epp._read = MagicMock(return_value=None)

        with self.assertRaises(EppCommunicatorException) as ctx:
            epp.connect()

        self.assertIn("Could not setup a secure connection", str(ctx.exception))
        self.assertFalse(epp.is_connected)
        self.assertIsNone(epp._ssl_socket)
        self.assertIsNone(epp.greeting)

    def test_execute_raw_logout_success_end_session_disconnects(self):
        """Raw logout command returning code 1500 (SUCCESS_END_SESSION) triggers disconnect."""
        epp = EppCommunicator('localhost', '700', user='userA', password='passA')
        epp._ssl_socket = MagicMock()
        epp._socket = MagicMock()
        epp.greeting = b'greeting'
        epp._logged_in = True
        self.assertTrue(epp.is_connected)
        self.assertTrue(epp.is_logged_in)

        xml_resp = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><result code="1500"><msg>Command completed successfully; end of session</msg></result>'
            '<trID><clTRID>ABC</clTRID><svTRID>XYZ</svTRID></trID>'
            '</response></epp>'
        )
        epp._execute_command = MagicMock(return_value=xml_resp.encode('utf-8'))

        res = epp.execute("<command><logout/></command>")
        self.assertEqual(res.code, 1500)
        self.assertFalse(epp.is_connected)
        self.assertFalse(epp.is_logged_in)
        self.assertIsNone(epp._ssl_socket)

        # Subsequent context entry must reconnect and re-authenticate instead of skipping
        epp.connect = MagicMock(side_effect=lambda: setattr(epp, '_ssl_socket', MagicMock()))
        epp.login = MagicMock(side_effect=lambda *a, **k: setattr(epp, '_logged_in', True))
        epp.logout = MagicMock()

        with epp as client:
            epp.connect.assert_called_once()
            epp.login.assert_called_once_with('userA', 'passA', [])
            self.assertTrue(client.is_connected)
            self.assertTrue(client.is_logged_in)

    def test_reconnect_authenticated_instance_resets_auth_and_context_reauthenticates(self):
        """Reconnecting an already authenticated instance resets _logged_in so subsequent context entry authenticates."""
        epp = EppCommunicator('localhost', '700', user='userA', password='passA', dry_run=True)
        # Establish authenticated session
        epp.connect()
        epp.login('userA', 'passA')
        self.assertTrue(epp.is_connected)
        self.assertTrue(epp.is_logged_in)

        # Fresh transport connect() must reset authentication state
        epp.connect()
        self.assertTrue(epp.is_connected)
        self.assertFalse(epp.is_logged_in)

        # Entering context now should NOT skip login
        with epp:
            self.assertTrue(epp.is_connected)
            self.assertTrue(epp.is_logged_in)

        self.assertFalse(epp.is_logged_in)

    def test_duplicate_login_rejected_locally_and_preserves_exit_logout(self):
        """Duplicate login on an authenticated session is rejected locally and preserves session tracking for exit logout."""
        epp = EppCommunicator('localhost', '700', user='userA', password='passA')
        epp.connect = MagicMock(side_effect=lambda: setattr(epp, '_ssl_socket', MagicMock()))
        epp.execute = MagicMock(return_value=MagicMock(code=1000, message='OK'))
        epp.logout = MagicMock()

        with epp:
            self.assertTrue(epp.is_logged_in)
            # Attempt duplicate login
            with self.assertRaises(EppCommunicatorException) as ctx:
                epp.login('userB', 'passB')
            self.assertIn("Already logged in to EPP server", str(ctx.exception))
            # State must remain tracked and logged in
            self.assertTrue(epp.is_logged_in)
            self.assertEqual(epp.user, 'userA')

        # Context exit must NOT skip logout
        epp.logout.assert_called_once()

    def test_raw_login_via_execute_synchronizes_logged_in_and_context_exit_logs_out(self):
        """Raw <login> XML executed via execute() sets _logged_in and triggers logout on context exit."""
        epp = EppCommunicator('localhost', '700')
        epp.connect = MagicMock(side_effect=lambda: setattr(epp, '_ssl_socket', MagicMock()))
        epp.logout = MagicMock()

        raw_login_xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0"><command><login>'
            '<clID>rawUser</clID><pw>rawPass</pw>'
            '<options><version>1.0</version><lang>en</lang></options>'
            '<svcs><objURI>urn:ietf:params:xml:ns:domain-1.0</objURI>'
            '<svcExtension><extURI>urn:ietf:params:xml:ns:secDNS-1.1</extURI></svcExtension>'
            '</svcs></login></command></epp>'
        )
        login_resp_xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><result code="1000"><msg>Command completed successfully</msg></result>'
            '<trID><clTRID>ABC</clTRID><svTRID>XYZ</svTRID></trID>'
            '</response></epp>'
        )
        epp._execute_command = MagicMock(return_value=login_resp_xml.encode('utf-8'))
        epp.greeting = b'greeting'

        with epp:
            self.assertFalse(epp.is_logged_in)
            res = epp.execute(raw_login_xml)
            self.assertEqual(res.code, 1000)
            self.assertTrue(epp.is_logged_in)
            self.assertEqual(epp.user, 'rawUser')
            self.assertEqual(epp._password, 'rawPass')
            self.assertEqual(epp.extensions, ['urn:ietf:params:xml:ns:secDNS-1.1'])

        epp.logout.assert_called_once()

    def test_raw_login_with_constructor_credentials_prevents_duplicate_login_on_context_entry(self):
        """Raw login on connected instance sets _logged_in so subsequent context entry skips duplicate login."""
        epp = EppCommunicator('localhost', '700', user='admin', password='secret')
        epp._ssl_socket = MagicMock()
        epp.greeting = b'greeting'

        raw_login_xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0"><command><login>'
            '<clID>admin</clID><pw>secret</pw>'
            '</login></command></epp>'
        )
        login_resp_xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><result code="1000"><msg>Command completed successfully</msg></result>'
            '<trID><clTRID>ABC</clTRID><svTRID>XYZ</svTRID></trID>'
            '</response></epp>'
        )
        epp._execute_command = MagicMock(return_value=login_resp_xml.encode('utf-8'))

        epp.execute(raw_login_xml)
        self.assertTrue(epp.is_logged_in)

        # Context entry should detect active login and skip calling login()
        epp.login = MagicMock()
        epp.logout = MagicMock()

        with epp:
            epp.login.assert_not_called()

    def test_non_login_command_returning_1000_does_not_set_logged_in(self):
        """Non-login commands returning code 1000 do not mistakenly set _logged_in."""
        epp = EppCommunicator('localhost', '700')
        epp._ssl_socket = MagicMock()
        epp.greeting = b'greeting'
        self.assertFalse(epp.is_logged_in)

        domain_check_xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0"><command>'
            '<check><domain:check xmlns:domain="urn:ietf:params:xml:ns:domain-1.0">'
            '<domain:name>example.com</domain:name>'
            '</domain:check></check></command></epp>'
        )
        check_resp_xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><result code="1000"><msg>Command completed successfully</msg></result>'
            '<trID><clTRID>ABC</clTRID><svTRID>XYZ</svTRID></trID>'
            '</response></epp>'
        )
        epp._execute_command = MagicMock(return_value=check_resp_xml.encode('utf-8'))

        epp.execute(domain_check_xml)
        self.assertFalse(epp.is_logged_in)

    def test_failed_raw_login_keeps_logged_in_false(self):
        """Failed raw login command (code 2200) does not set _logged_in to True."""
        epp = EppCommunicator('localhost', '700')
        epp._ssl_socket = MagicMock()
        epp.greeting = b'greeting'

        raw_login_xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0"><command><login>'
            '<clID>badUser</clID><pw>badPass</pw>'
            '</login></command></epp>'
        )
        fail_resp_xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><result code="2200"><msg>Authentication error</msg></result>'
            '<trID><clTRID>ABC</clTRID><svTRID>XYZ</svTRID></trID>'
            '</response></epp>'
        )
        epp._execute_command = MagicMock(return_value=fail_resp_xml.encode('utf-8'))

        res = epp.execute(raw_login_xml)
        self.assertEqual(res.code, 2200)
        self.assertFalse(epp.is_logged_in)

    def test_raw_login_dry_run_synchronizes_state(self):
        """A simulated login changes session status without replacing live settings."""
        epp = EppCommunicator('localhost', '700', dry_run=True)
        raw_login_xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0"><command><login>'
            '<clID>dryRawUser</clID><pw>dryRawPass</pw>'
            '</login></command></epp>'
        )
        with epp:
            self.assertFalse(epp.is_logged_in)
            epp.execute(raw_login_xml)
            self.assertTrue(epp.is_logged_in)
            self.assertIsNone(epp.user)
            self.assertIsNone(epp._password)

        self.assertFalse(epp.is_logged_in)

    def test_extract_login_info_edge_cases(self):
        """Test edge cases in _extract_login_info static method."""
        # Not containing '<login'
        self.assertIsNone(EppCommunicator._extract_login_info("<command><check/></command>"))
        # Contains '<login' but no <command> tag
        self.assertIsNone(EppCommunicator._extract_login_info("<login><clID>user</clID></login>"))
        # Contains <command> but no direct <login> tag
        self.assertIsNone(EppCommunicator._extract_login_info("<command><check><name><login/></name></check></command>"))
        # With patch raising Exception in BeautifulSoup
        with patch('pyepp.epp.BeautifulSoup', side_effect=Exception("Parsing error")):
            self.assertIsNone(EppCommunicator._extract_login_info("<command><login/></command>"))

    def test_extract_login_info_preserves_password_whitespace(self):
        """Verify that password leading and trailing whitespace is preserved verbatim."""
        xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0"><command><login>'
            '<clID>  spaced_user  </clID>'
            '<pw>  secret with spaces  </pw>'
            '</login></command></epp>'
        )
        login_info = EppCommunicator._extract_login_info(xml)
        self.assertIsNotNone(login_info)
        user, password, ext_uris = login_info
        self.assertEqual(user, "spaced_user")
        self.assertEqual(password, "  secret with spaces  ")
        self.assertEqual(ext_uris, [])

    def test_rendered_login_xml_prevents_duplicate_namespace_prefixes(self):
        """Verify rendered login XML emits full URIs unchanged and prefixes suffix-style extensions."""
        epp = EppCommunicator('localhost', '700')
        epp.execute = MagicMock(return_value=MagicMock(code=1000))

        epp.login(
            'my_user',
            'my_pass',
            extensions=[
                'urn:ietf:params:xml:ns:secDNS-1.1',
                'urn:ietf:params:xml:ns:fee-0.10',
                'rgp-1.0',
                'http://custom.registry/epp/ext-1.0',
            ],
        )

        rendered_xml = epp.execute.call_args[0][0]
        # Never duplicate urn: prefix
        self.assertNotIn("urn:ietf:params:xml:ns:urn:", rendered_xml)
        # secDNS-1.1 should appear only once (not duplicated)
        self.assertEqual(rendered_xml.count("urn:ietf:params:xml:ns:secDNS-1.1"), 1)
        # Full URN emitted cleanly
        self.assertIn("<extURI>urn:ietf:params:xml:ns:fee-0.10</extURI>", rendered_xml)
        # Suffix-style input gets prefix prepended
        self.assertIn("<extURI>urn:ietf:params:xml:ns:rgp-1.0</extURI>", rendered_xml)
        # Custom URI with scheme emitted cleanly without urn prefix
        self.assertIn("<extURI>http://custom.registry/epp/ext-1.0</extURI>", rendered_xml)

    def test_reused_communicator_after_raw_login_rendered_xml(self):
        """Communicator with cached extensions from raw login renders clean XML without duplicate prefixes."""
        epp = EppCommunicator('localhost', '700')
        raw_login_xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0"><command><login>'
            '<clID>rawUser</clID><pw>rawPass</pw>'
            '<svcs>'
            '<svcExtension>'
            '<extURI>urn:ietf:params:xml:ns:secDNS-1.1</extURI>'
            '<extURI>urn:ietf:params:xml:ns:fee-0.10</extURI>'
            '</svcExtension>'
            '</svcs>'
            '</login></command></epp>'
        )
        login_resp_xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><result code="1000"><msg>OK</msg></result>'
            '<trID><clTRID>ABC</clTRID><svTRID>XYZ</svTRID></trID>'
            '</response></epp>'
        )
        epp._execute_command = MagicMock(return_value=login_resp_xml.encode('utf-8'))
        epp.greeting = b'greeting'

        # Execute raw login; populates _extensions with full URIs
        epp.execute(raw_login_xml)
        self.assertEqual(epp.extensions, [
            'urn:ietf:params:xml:ns:secDNS-1.1',
            'urn:ietf:params:xml:ns:fee-0.10',
        ])

        # Disconnect so next login is permitted
        epp.disconnect()

        # Call epp.login() which reuses self._extensions
        epp.execute = MagicMock(return_value=MagicMock(code=1000))
        epp.login('rawUser', 'rawPass')

        rendered_xml = epp.execute.call_args[0][0]
        self.assertNotIn("urn:ietf:params:xml:ns:urn:", rendered_xml)
        self.assertEqual(rendered_xml.count("urn:ietf:params:xml:ns:secDNS-1.1"), 1)
        self.assertIn("<extURI>urn:ietf:params:xml:ns:fee-0.10</extURI>", rendered_xml)

    def test_raw_dry_run_logout_sequence_disconnects_session(self):
        """Raw logout command through execute() in dry-run mode clears is_logged_in and is_connected."""
        epp = EppCommunicator('localhost', '700', dry_run=True, user='dryUser', password='dryPass')
        epp.connect()
        epp.login('dryUser', 'dryPass')
        self.assertTrue(epp.is_connected)
        self.assertTrue(epp.is_logged_in)

        # Execute raw logout through execute() API
        raw_logout_xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<command><logout/></command>'
            '</epp>'
        )
        res = epp.execute(raw_logout_xml)
        self.assertEqual(res.code, 1000)
        self.assertTrue(res.dry_run)
        # Session state must be cleared
        self.assertFalse(epp.is_connected)
        self.assertFalse(epp.is_logged_in)

        # Subsequent context entry must connect and authenticate instead of skipping
        with epp:
            self.assertTrue(epp.is_connected)
            self.assertTrue(epp.is_logged_in)

        self.assertFalse(epp.is_logged_in)

    def test_is_logout_command_edge_cases(self):
        """Verify _is_logout_command static method edge cases."""
        # Not containing 'logout'
        self.assertFalse(EppCommunicator._is_logout_command("<command><check/></command>"))
        # Contains 'logout' but no <command> tag
        self.assertFalse(EppCommunicator._is_logout_command("<logout/>"))
        # Contains <command> but logout is not direct child
        self.assertFalse(EppCommunicator._is_logout_command("<command><check><logout/></check></command>"))
        # Exception during parsing
        with patch('pyepp.epp.BeautifulSoup', side_effect=Exception("Parsing error")):
            self.assertFalse(EppCommunicator._is_logout_command("<command><logout/></command>"))


class EppClientTransactionIdTest(unittest.TestCase):
    """Unit tests for client transaction ID validation and extraction (RFC 5730)."""

    def test_extract_client_transaction_id_standard(self):
        """Extract clTRID from standard EPP XML."""
        xml = "<epp><command><clTRID>UUID-1234</clTRID></command></epp>"
        self.assertEqual(EppCommunicator._extract_client_transaction_id(xml), "UUID-1234")

    def test_extract_client_transaction_id_prefixed(self):
        """Extract clTRID with XML namespace prefix."""
        xml = (
            '<epp:epp xmlns:epp="urn:ietf:params:xml:ns:epp-1.0">'
            '<epp:command><epp:clTRID>PREFIX-5678</epp:clTRID></epp:command></epp:epp>'
        )
        self.assertEqual(EppCommunicator._extract_client_transaction_id(xml), "PREFIX-5678")

    def test_extract_client_transaction_id_whitespace_normalized(self):
        """Ensure whitespace is stripped from clTRID."""
        xml = "<epp><command><clTRID>   TRID-SPACES   </clTRID></command></epp>"
        self.assertEqual(EppCommunicator._extract_client_transaction_id(xml), "TRID-SPACES")

    def test_extract_client_transaction_id_empty_and_missing(self):
        """Return None when clTRID tag is empty, whitespace-only, or absent."""
        self.assertIsNone(
            EppCommunicator._extract_client_transaction_id("<epp><command><clTRID></clTRID></command></epp>")
        )
        self.assertIsNone(
            EppCommunicator._extract_client_transaction_id("<epp><command><clTRID>   </clTRID></command></epp>")
        )
        self.assertIsNone(
            EppCommunicator._extract_client_transaction_id("<epp><command><clTRID>\n\t  \n</clTRID></command></epp>")
        )
        self.assertIsNone(
            EppCommunicator._extract_client_transaction_id("<epp><command><login/></command></epp>")
        )
        self.assertIsNone(
            EppCommunicator._extract_client_transaction_id("<epp><clTRID>NO-CMD</clTRID></epp>")
        )
        self.assertIsNone(EppCommunicator._extract_client_transaction_id(""))
        self.assertIsNone(EppCommunicator._extract_client_transaction_id(None))
        self.assertIsNone(_tag_text(None, CLTRID_TAG_REGEX))

    def test_extract_client_transaction_id_bytes_input(self):
        """Support bytes input for clTRID extraction."""
        xml_bytes = b"<epp><command><clTRID>BYTES-TRID-99</clTRID></command></epp>"
        self.assertEqual(EppCommunicator._extract_client_transaction_id(xml_bytes), "BYTES-TRID-99")

    def test_extract_client_transaction_id_undecodable_bytes(self):
        """Handle undecodable bytes gracefully without raising exception."""
        invalid_bytes = b"\xff\xfe\xfd clTRID invalid"
        self.assertIsNone(EppCommunicator._extract_client_transaction_id(invalid_bytes))

    def test_extract_client_transaction_id_parsing_exception(self):
        """Handle parsing exceptions gracefully."""
        with patch('pyepp.epp.BeautifulSoup', side_effect=Exception("Parsing error")):
            self.assertIsNone(EppCommunicator._extract_client_transaction_id("<clTRID>ERR</clTRID>"))

    def test_mismatch_exception_attributes_and_inheritance(self):
        """Verify EppTransactionMismatchException fields and inheritance."""
        exc = EppTransactionMismatchException(
            "Mismatch",
            expected_transaction_id="EXP",
            received_transaction_id="RCV",
        )
        self.assertIsInstance(exc, EppCommunicatorException)
        self.assertEqual(exc.expected_transaction_id, "EXP")
        self.assertEqual(exc.received_transaction_id, "RCV")
        self.assertEqual(str(exc), "Mismatch")

    def test_execute_matching_client_transaction_id(self):
        """Execute command successfully when request and response clTRID match."""
        epp = EppCommunicator('localhost', '700')
        epp._ssl_socket = MagicMock()
        epp.greeting = b'greeting'

        cmd = '<epp><command><check/><clTRID>MATCH-100</clTRID></command></epp>'
        xml_resp = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><result code="1000"><msg>Command completed successfully</msg></result>'
            '<trID><clTRID>MATCH-100</clTRID><svTRID>SRV-1</svTRID></trID>'
            '</response></epp>'
        )
        epp._execute_command = MagicMock(return_value=xml_resp.encode('utf-8'))

        res = epp.execute(cmd)
        self.assertEqual(res.code, 1000)
        self.assertEqual(res.client_transaction_id, "MATCH-100")

    def test_execute_mismatched_client_transaction_id_raises_and_disconnects(self):
        """Execute command raises EppTransactionMismatchException and disconnects on clTRID mismatch."""
        epp = EppCommunicator('localhost', '700')
        epp._ssl_socket = MagicMock()
        epp._socket = MagicMock()
        epp.greeting = b'greeting'
        epp._logged_in = True

        cmd = '<epp><command><domain:info/><clTRID>DOMAIN-INFO-REQ</clTRID></command></epp>'
        # Server returns response with a different transaction ID (e.g., buffered contact:create response)
        xml_resp = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><result code="1000"><msg>Command completed successfully</msg></result>'
            '<trID><clTRID>OLD-CONTACT-CREATE</clTRID><svTRID>SRV-2</svTRID></trID>'
            '</response></epp>'
        )
        epp._execute_command = MagicMock(return_value=xml_resp.encode('utf-8'))

        with self.assertRaises(EppTransactionMismatchException) as ctx:
            epp.execute(cmd)

        self.assertEqual(ctx.exception.expected_transaction_id, "DOMAIN-INFO-REQ")
        self.assertEqual(ctx.exception.received_transaction_id, "OLD-CONTACT-CREATE")
        self.assertIn("DOMAIN-INFO-REQ", str(ctx.exception))
        self.assertIn("OLD-CONTACT-CREATE", str(ctx.exception))
        # Connection must be cleanly disconnected to prevent pipeline corruption
        self.assertFalse(epp.is_connected)
        self.assertFalse(epp.is_logged_in)

    def test_execute_missing_response_client_transaction_id_raises_and_disconnects(self):
        """Execute command raises EppTransactionMismatchException when server omits expected clTRID."""
        epp = EppCommunicator('localhost', '700')
        epp._ssl_socket = MagicMock()
        epp._socket = MagicMock()
        epp.greeting = b'greeting'
        epp._logged_in = True

        cmd = '<epp><command><host:info/><clTRID>HOST-INFO-REQ</clTRID></command></epp>'
        # Server response lacks <clTRID>
        xml_resp = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><result code="1000"><msg>Command completed successfully</msg></result>'
            '<trID><svTRID>SRV-3</svTRID></trID>'
            '</response></epp>'
        )
        epp._execute_command = MagicMock(return_value=xml_resp.encode('utf-8'))

        with self.assertRaises(EppTransactionMismatchException) as ctx:
            epp.execute(cmd)

        self.assertEqual(ctx.exception.expected_transaction_id, "HOST-INFO-REQ")
        self.assertIsNone(ctx.exception.received_transaction_id)
        self.assertFalse(epp.is_connected)
        self.assertFalse(epp.is_logged_in)

    def test_execute_no_cltrid_in_request_bypasses_validation(self):
        """Commands without clTRID (e.g. login, logout, raw XML) do not enforce clTRID validation."""
        epp = EppCommunicator('localhost', '700')
        epp._ssl_socket = MagicMock()
        epp.greeting = b'greeting'

        cmd = '<epp><command><logout/></command></epp>'
        # Server response has clTRID ABC
        xml_resp = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><result code="1500"><msg>Command completed successfully; end of session</msg></result>'
            '<trID><clTRID>SERVER-ECHO-ABC</clTRID><svTRID>SRV-4</svTRID></trID>'
            '</response></epp>'
        )
        epp._execute_command = MagicMock(return_value=xml_resp.encode('utf-8'))

        res = epp.execute(cmd)
        self.assertEqual(res.code, 1500)
        self.assertEqual(res.client_transaction_id, "SERVER-ECHO-ABC")

    def test_execute_prefixed_namespace_cltrid_matching(self):
        """Matching clTRID with XML prefixes in request and response succeeds."""
        epp = EppCommunicator('localhost', '700')
        epp._ssl_socket = MagicMock()
        epp.greeting = b'greeting'

        cmd = (
            '<epp:epp xmlns:epp="urn:ietf:params:xml:ns:epp-1.0">'
            '<epp:command><epp:check/><epp:clTRID>PREFIX-UUID</epp:clTRID></epp:command></epp:epp>'
        )
        xml_resp = (
            '<epp:epp xmlns:epp="urn:ietf:params:xml:ns:epp-1.0">'
            '<epp:response><epp:result code="1000"><epp:msg>OK</epp:msg></epp:result>'
            '<epp:trID><epp:clTRID>PREFIX-UUID</epp:clTRID><epp:svTRID>SRV-5</epp:svTRID></epp:trID>'
            '</epp:response></epp:epp>'
        )
        epp._execute_command = MagicMock(return_value=xml_resp.encode('utf-8'))

        res = epp.execute(cmd)
        self.assertEqual(res.code, 1000)
        self.assertEqual(res.client_transaction_id, "PREFIX-UUID")

    def test_extract_client_transaction_id_escaped_entities(self):
        """Extract clTRID with escaped XML entities (e.g. &amp;) and ensure decoded text matches."""
        xml = '<epp><command><clTRID>REQ&amp;123&lt;456&gt;</clTRID></command></epp>'
        self.assertEqual(EppCommunicator._extract_client_transaction_id(xml), "REQ&123<456>")

    def test_extract_client_transaction_id_cdata(self):
        """Extract clTRID wrapped in CDATA section."""
        xml = '<epp><command><clTRID><![CDATA[REQ-CDATA-999]]></clTRID></command></epp>'
        self.assertEqual(EppCommunicator._extract_client_transaction_id(xml), "REQ-CDATA-999")

    def test_extract_client_transaction_id_space_in_closing_tag(self):
        """Extract clTRID when closing tag has whitespace (e.g. </clTRID >)."""
        xml = '<epp><command><clTRID >REQ-SPACE-TAG</clTRID ></command></epp>'
        self.assertEqual(EppCommunicator._extract_client_transaction_id(xml), "REQ-SPACE-TAG")

    def test_execute_escaped_entities_match_decoded_response(self):
        """Execute command where request contains escaped entity and response echoes escaped entity."""
        epp = EppCommunicator('localhost', '700')
        epp._ssl_socket = MagicMock()
        epp.greeting = b'greeting'

        cmd = '<epp><command><check/><clTRID>REQ&amp;123</clTRID></command></epp>'
        xml_resp = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><result code="1000"><msg>OK</msg></result>'
            '<trID><clTRID>REQ&amp;123</clTRID><svTRID>SRV-ESC</svTRID></trID>'
            '</response></epp>'
        )
        epp._execute_command = MagicMock(return_value=xml_resp.encode('utf-8'))

        res = epp.execute(cmd)
        self.assertEqual(res.code, 1000)
        self.assertEqual(res.client_transaction_id, "REQ&123")
        self.assertEqual(res.server_transaction_id, "SRV-ESC")

    def test_execute_poll_response_with_historical_patrid_cltrid(self):
        """Scope clTRID extraction to trID block, ignoring preceding historical clTRID in poll resData."""
        epp = EppCommunicator('localhost', '700')
        epp._ssl_socket = MagicMock()
        epp.greeting = b'greeting'

        cmd = '<epp><command><poll op="req"/><clTRID>CURRENT-POLL-REQ-777</clTRID></command></epp>'
        # Response contains resData with an earlier command's historical paTRID/clTRID before trID/clTRID
        xml_resp = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response>'
            '  <result code="1301"><msg>Command completed successfully; ack to dequeue</msg></result>'
            '  <msgQ count="5" id="12345"/>'
            '  <resData>'
            '    <domain:panData xmlns:domain="urn:ietf:params:xml:ns:domain-1.0">'
            '      <domain:name>example.com</domain:name>'
            '      <domain:paTRID>'
            '        <clTRID>HISTORICAL-REQ-111</clTRID>'
            '        <svTRID>HISTORICAL-SRV-222</svTRID>'
            '      </domain:paTRID>'
            '    </domain:panData>'
            '  </resData>'
            '  <trID>'
            '    <clTRID>CURRENT-POLL-REQ-777</clTRID>'
            '    <svTRID>CURRENT-SRV-888</svTRID>'
            '  </trID>'
            '</response>'
            '</epp>'
        )
        epp._execute_command = MagicMock(return_value=xml_resp.encode('utf-8'))

        res = epp.execute(cmd)
        self.assertEqual(res.code, 1301)
        self.assertEqual(res.client_transaction_id, "CURRENT-POLL-REQ-777")
        self.assertEqual(res.server_transaction_id, "CURRENT-SRV-888")

    def test_execute_namespace_prefixed_svtrid(self):
        """Extract server_transaction_id when server uses namespace-prefixed epp:svTRID."""
        epp = EppCommunicator('localhost', '700')
        epp._ssl_socket = MagicMock()
        epp.greeting = b'greeting'

        cmd = (
            '<epp:epp xmlns:epp="urn:ietf:params:xml:ns:epp-1.0">'
            '<epp:command><epp:check/><epp:clTRID>CL-TEST-1</epp:clTRID></epp:command></epp:epp>'
        )
        xml_resp = (
            '<epp:epp xmlns:epp="urn:ietf:params:xml:ns:epp-1.0">'
            '<epp:response><epp:result code="1000"><epp:msg>OK</epp:msg></epp:result>'
            '<epp:trID><epp:clTRID>CL-TEST-1</epp:clTRID><epp:svTRID>REGISTRY-PREFIXED-SVTRID</epp:svTRID></epp:trID>'
            '</epp:response></epp:epp>'
        )
        epp._execute_command = MagicMock(return_value=xml_resp.encode('utf-8'))

        res = epp.execute(cmd)
        self.assertEqual(res.code, 1000)
        self.assertEqual(res.client_transaction_id, "CL-TEST-1")
        self.assertEqual(res.server_transaction_id, "REGISTRY-PREFIXED-SVTRID")

    def test_xml_schema_token_repeated_spaces_collapsed(self):
        """Collapse multiple XML spaces, tabs, and newlines per XML Schema token rules."""
        xml = '<epp><command><clTRID>  REQ \t\n  123   ABC  </clTRID></command></epp>'
        self.assertEqual(EppCommunicator._extract_client_transaction_id(xml), "REQ 123 ABC")

    def test_xml_schema_token_non_xml_whitespace_u00a0_preserved(self):
        """Preserve non-XML whitespace characters such as U+00A0 per XML Schema token rules."""
        xml = '<epp><command><clTRID>\u00a0REQ-123\u00a0</clTRID></command></epp>'
        self.assertEqual(EppCommunicator._extract_client_transaction_id(xml), "\u00a0REQ-123\u00a0")

    def test_execute_repeated_spaces_in_request_match_collapsed_response(self):
        """Request with repeated spaces matches response echoing collapsed single space."""
        epp = EppCommunicator('localhost', '700')
        epp._ssl_socket = MagicMock()
        epp.greeting = b'greeting'

        cmd = '<epp><command><check/><clTRID>  REQ    123  </clTRID></command></epp>'
        # Server echoes collapsed token
        xml_resp = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><result code="1000"><msg>OK</msg></result>'
            '<trID><clTRID>REQ 123</clTRID><svTRID>SRV-COLLAPSE</svTRID></trID>'
            '</response></epp>'
        )
        epp._execute_command = MagicMock(return_value=xml_resp.encode('utf-8'))

        res = epp.execute(cmd)
        self.assertEqual(res.code, 1000)
        self.assertEqual(res.client_transaction_id, "REQ 123")

    def test_execute_non_xml_whitespace_u00a0_distinguishes_ids(self):
        """Distinct IDs with U+00A0 vs stripped are not falsely matched."""
        epp = EppCommunicator('localhost', '700')
        epp._ssl_socket = MagicMock()
        epp._socket = MagicMock()
        epp.greeting = b'greeting'
        epp._logged_in = True

        cmd = '<epp><command><check/><clTRID>\u00a0REQ-123\u00a0</clTRID></command></epp>'
        # Server response lacks U+00A0
        xml_resp = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><result code="1000"><msg>OK</msg></result>'
            '<trID><clTRID>REQ-123</clTRID><svTRID>SRV-U00A0</svTRID></trID>'
            '</response></epp>'
        )
        epp._execute_command = MagicMock(return_value=xml_resp.encode('utf-8'))

        with self.assertRaises(EppTransactionMismatchException) as ctx:
            epp.execute(cmd)

        self.assertEqual(ctx.exception.expected_transaction_id, "\u00a0REQ-123\u00a0")
        self.assertEqual(ctx.exception.received_transaction_id, "REQ-123")

    def test_extract_client_transaction_id_extension_preceding_actual_request_id(self):
        """Select direct child of <command>, ignoring preceding extension clTRID elements."""
        xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '  <command>'
            '    <check/>'
            '    <extension>'
            '      <customExt:ext xmlns:customExt="urn:custom">'
            '        <customExt:clTRID>EXTENSION-TRID-IGNORE</customExt:clTRID>'
            '      </customExt:ext>'
            '    </extension>'
            '    <clTRID>ACTUAL-REQUEST-TRID-OK</clTRID>'
            '  </command>'
            '</epp>'
        )
        self.assertEqual(
            EppCommunicator._extract_client_transaction_id(xml),
            "ACTUAL-REQUEST-TRID-OK"
        )

    def test_extract_client_transaction_id_empty_extension_cltrid_preceding_command_cltrid(self):
        """Ensure empty extension clTRID preceding command clTRID does not disable validation."""
        xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '  <command>'
            '    <check/>'
            '    <extension>'
            '      <customExt:ext xmlns:customExt="urn:custom">'
            '        <customExt:clTRID></customExt:clTRID>'
            '      </customExt:ext>'
            '    </extension>'
            '    <clTRID>COMMAND-LEVEL-TRID-2</clTRID>'
            '  </command>'
            '</epp>'
        )
        self.assertEqual(
            EppCommunicator._extract_client_transaction_id(xml),
            "COMMAND-LEVEL-TRID-2"
        )

    def test_execute_extension_cltrid_preceding_command_cltrid_succeeds(self):
        """Execute command where extension contains a clTRID before command clTRID."""
        epp = EppCommunicator('localhost', '700')
        epp._ssl_socket = MagicMock()
        epp.greeting = b'greeting'

        cmd = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '  <command>'
            '    <check/>'
            '    <extension>'
            '      <customExt:ext xmlns:customExt="urn:custom">'
            '        <customExt:clTRID>EXTENSION-TRID-DIFFERENT</customExt:clTRID>'
            '      </customExt:ext>'
            '    </extension>'
            '    <clTRID>COMMAND-LEVEL-TRID</clTRID>'
            '  </command>'
            '</epp>'
        )
        xml_resp = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><result code="1000"><msg>OK</msg></result>'
            '<trID><clTRID>COMMAND-LEVEL-TRID</clTRID><svTRID>SRV-EXT-CHECK</svTRID></trID>'
            '</response></epp>'
        )
        epp._execute_command = MagicMock(return_value=xml_resp.encode('utf-8'))

        res = epp.execute(cmd)
        self.assertEqual(res.code, 1000)
        self.assertEqual(res.client_transaction_id, "COMMAND-LEVEL-TRID")

    def test_execute_response_with_nested_payload_trid_in_extension(self):
        """Restrict trID lookup to direct child of <response>, ignoring nested payload trID blocks."""
        epp = EppCommunicator('localhost', '700')
        epp._ssl_socket = MagicMock()
        epp.greeting = b'greeting'

        cmd = '<epp><command><check/><clTRID>TOP-LEVEL-REQ-TRID</clTRID></command></epp>'
        # Response has an extension containing a nested trID block before the top-level response/trID
        xml_resp = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response>'
            '  <result code="1000"><msg>OK</msg></result>'
            '  <extension>'
            '    <customExt:ext xmlns:customExt="urn:custom">'
            '      <customExt:trID>'
            '        <customExt:clTRID>NESTED-PAYLOAD-TRID-IGNORE</customExt:clTRID>'
            '        <customExt:svTRID>NESTED-PAYLOAD-SVTRID-IGNORE</customExt:svTRID>'
            '      </customExt:trID>'
            '    </customExt:ext>'
            '  </extension>'
            '  <trID>'
            '    <clTRID>TOP-LEVEL-REQ-TRID</clTRID>'
            '    <svTRID>TOP-LEVEL-SERVER-TRID</svTRID>'
            '  </trID>'
            '</response>'
            '</epp>'
        )
        epp._execute_command = MagicMock(return_value=xml_resp.encode('utf-8'))

        res = epp.execute(cmd)
        self.assertEqual(res.code, 1000)
        self.assertIsInstance(res.raw_response, str)
        self.assertEqual(res.raw_response, xml_resp)
        self.assertEqual(res.client_transaction_id, "TOP-LEVEL-REQ-TRID")
        self.assertEqual(res.server_transaction_id, "TOP-LEVEL-SERVER-TRID")
        json.dumps(res.to_dict())

    def test_execute_missing_result_code_raises_communicator_exception(self):
        """Raise EppCommunicatorException when response lacks a valid result code."""
        epp = EppCommunicator('localhost', '700')
        epp._ssl_socket = MagicMock()
        epp.greeting = b'greeting'

        cmd = '<epp><command><check/><clTRID>TEST-NO-CODE</clTRID></command></epp>'
        xml_resp = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><trID><clTRID>TEST-NO-CODE</clTRID><svTRID>SRV-1</svTRID></trID></response>'
            '</epp>'
        )
        epp._execute_command = MagicMock(return_value=xml_resp.encode('utf-8'))

        with self.assertRaises(EppCommunicatorException) as ctx:
            epp.execute(cmd)
        self.assertIn("Could not get result code", str(ctx.exception))


class EppCommunicatorFacadeTest(unittest.TestCase):
    """
    Unit tests for the unified client facade on EppCommunicator.
    """

    def setUp(self):
        self.epp = EppCommunicator("localhost", "700")

    def test_lazy_initialization(self):
        """Sub-clients are lazily initialized on first access, remaining None until accessed."""
        # Initial internal state must be None and not yet instantiated in instance dict
        self.assertIsNone(self.epp._domain)
        self.assertIsNone(self.epp._contact)
        self.assertIsNone(self.epp._host)
        self.assertIsNone(self.epp._poll)
        self.assertNotIn("_domain", self.epp.__dict__)
        self.assertNotIn("_contact", self.epp.__dict__)
        self.assertNotIn("_host", self.epp.__dict__)
        self.assertNotIn("_poll", self.epp.__dict__)

        from pyepp.domain import Domain
        from pyepp.contact import Contact
        from pyepp.host import Host
        from pyepp.poll import Poll

        domain_client = self.epp.domain
        self.assertIsInstance(domain_client, Domain)
        self.assertIn("_domain", self.epp.__dict__)

        contact_client = self.epp.contact
        self.assertIsInstance(contact_client, Contact)
        self.assertIn("_contact", self.epp.__dict__)

        host_client = self.epp.host
        self.assertIsInstance(host_client, Host)
        self.assertIn("_host", self.epp.__dict__)

        poll_client = self.epp.poll
        self.assertIsInstance(poll_client, Poll)
        self.assertIn("_poll", self.epp.__dict__)

    def test_cached_instance_identity(self):
        """Repeated property access returns the same cached instance (identity equality)."""
        self.assertIs(self.epp.domain, self.epp.domain)
        self.assertIs(self.epp.contact, self.epp.contact)
        self.assertIs(self.epp.host, self.epp.host)
        self.assertIs(self.epp.poll, self.epp.poll)

    def test_communicator_binding(self):
        """Sub-clients are bound to the parent EppCommunicator instance."""
        self.assertIs(self.epp.domain._epp_communicator, self.epp)
        self.assertIs(self.epp.contact._epp_communicator, self.epp)
        self.assertIs(self.epp.host._epp_communicator, self.epp)
        self.assertIs(self.epp.poll._epp_communicator, self.epp)

    def test_read_only_properties(self):
        """Facade sub-client properties are read-only and raise AttributeError on reassignment."""
        with self.assertRaises(AttributeError):
            self.epp.domain = None
        with self.assertRaises(AttributeError):
            self.epp.contact = None
        with self.assertRaises(AttributeError):
            self.epp.host = None
        with self.assertRaises(AttributeError):
            self.epp.poll = None

    def test_facade_domain_command_execution(self):
        """Commands dispatched via epp.domain execute through communicator."""
        mock_result = EppResultData(code=1000, message="Success", raw_response="raw", result_data=None, dry_run=True)
        self.epp.execute = MagicMock(return_value=mock_result)

        res = self.epp.domain.check(["example.nz"])
        self.assertIs(res, mock_result)
        self.epp.execute.assert_called_once()

    def test_facade_contact_command_execution(self):
        """Commands dispatched via epp.contact execute through communicator."""
        mock_result = EppResultData(code=1000, message="Success", raw_response="raw", result_data=None, dry_run=True)
        self.epp.execute = MagicMock(return_value=mock_result)

        res = self.epp.contact.check(["contact-1"])
        self.assertIs(res, mock_result)
        self.epp.execute.assert_called_once()

    def test_facade_host_command_execution(self):
        """Commands dispatched via epp.host execute through communicator."""
        mock_result = EppResultData(code=1000, message="Success", raw_response="raw", result_data=None, dry_run=True)
        self.epp.execute = MagicMock(return_value=mock_result)

        res = self.epp.host.check(["ns1.example.com"])
        self.assertIs(res, mock_result)
        self.epp.execute.assert_called_once()

    def test_facade_poll_command_execution(self):
        """Commands dispatched via epp.poll execute through communicator."""
        mock_result = EppResultData(code=1000, message="Success", raw_response="raw", result_data=None, dry_run=True)
        self.epp.execute = MagicMock(return_value=mock_result)

        res = self.epp.poll.request()
        self.assertIs(res, mock_result)
        self.epp.execute.assert_called_once()

    def test_facade_context_manager_and_reconnect_lifecycle(self):
        """Facade sub-clients remain functional across context manager entry, exit, and re-entry."""
        epp = EppCommunicator("localhost", "700", dry_run=True, user="test_user", password="test_password")

        # Prior to context entry, sub-client can be referenced
        domain_sub = epp.domain
        self.assertIs(domain_sub._epp_communicator, epp)

        # Enter context
        with epp as client:
            self.assertTrue(client.is_connected)
            self.assertTrue(client.is_logged_in)
            self.assertIs(client.domain, domain_sub)
            res = client.domain.check(["example.nz"])
            self.assertTrue(res.dry_run)

        # On exit, connection state is cleared
        self.assertFalse(epp.is_connected)
        self.assertFalse(epp.is_logged_in)

        # Re-enter context manager (reconnect & re-login)
        with epp as client_reconnect:
            self.assertTrue(client_reconnect.is_connected)
            self.assertTrue(client_reconnect.is_logged_in)
            self.assertIs(client_reconnect.domain, domain_sub)
            res_reconnect = client_reconnect.domain.check(["example.nz"])
            self.assertTrue(res_reconnect.dry_run)

    def test_facade_reconnect_after_disconnect(self):
        """Facade sub-clients remain bound to the communicator when disconnect and manual reconnect occur."""
        epp = EppCommunicator("localhost", "700", dry_run=True)
        epp.connect()
        self.assertTrue(epp.is_connected)

        contact_sub = epp.contact
        res = contact_sub.check(["contact-1"])
        self.assertTrue(res.dry_run)

        # Explicit disconnect
        epp.disconnect()
        self.assertFalse(epp.is_connected)

        # Reconnect
        epp.connect()
        self.assertTrue(epp.is_connected)
        self.assertIs(epp.contact, contact_sub)
        res2 = epp.contact.check(["contact-1"])
        self.assertTrue(res2.dry_run)

    def test_backward_compatibility_direct_instantiation(self):
        """Direct instantiation of Domain(epp), Contact(epp), etc. remains 100% backward compatible."""
        from pyepp.domain import Domain
        from pyepp.contact import Contact
        from pyepp.host import Host
        from pyepp.poll import Poll

        domain = Domain(self.epp)
        contact = Contact(self.epp)
        host = Host(self.epp)
        poll = Poll(self.epp)

        self.assertIs(domain._epp_communicator, self.epp)
        self.assertIs(contact._epp_communicator, self.epp)
        self.assertIs(host._epp_communicator, self.epp)
        self.assertIs(poll._epp_communicator, self.epp)
