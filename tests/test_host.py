"""
Host Name Mapping unit tests
"""
import unittest
from datetime import date
from unittest.mock import MagicMock, patch

from bs4 import BeautifulSoup

from pyepp.host import Host, HostData, IPAddressData
from pyepp.command_templates import HOST_CREATE_XML
from pyepp.epp import EppCommunicator, EppMalformedResponseException, EppResultData


class HostTest(unittest.TestCase):
    """
    Host mapping name unit tests
    """

    def setUp(self) -> None:
        self.maxDiff = None

    def test_check_unsuccessful(self) -> None:
        epp_communicator = MagicMock(EppCommunicator)
        host = Host(epp_communicator)
        expected_result = \
            EppResultData(**{'code': 2000, 'message': "Command completed unsuccessfully",
                             'reason': None, 'raw_response': "response", 'result_data': None})
        host.execute = MagicMock(return_value=expected_result)

        result = host.check(['test.host.nz'])

        self.assertEqual(result, expected_result)

    def test_check(self) -> None:
        epp_communicator = MagicMock(EppCommunicator)
        host = Host(epp_communicator)
        expected_result = EppResultData(**{'client_transaction_id': 'cc7d1dba-2c89-4934-9cd2-688f14aafc8c',
                           'code': 1000,
                           'message': 'Command completed successfully',
                           'raw_response': '<response>\n'
                                           '<result code="1000">\n'
                                           '<msg>Command completed successfully</msg>\n'
                                           '</result>\n'
                                           '<resData>\n'
                                           '<host:chkData>\n'
                                           '<host:cd>\n'
                                           '<host:name avail="true">test1.ehsan.nz</host:name>\n'
                                           '</host:cd>\n'
                                           '<host:cd>\n'
                                           '<host:name '
                                           'avail="false">0qx.test-3gudmj2badfgwhaubrm8douuldtkz4.co.nz</host:name>\n'
                                           '<host:reason>Selected host is not available</host:reason>\n'
                                           '</host:cd>\n'
                                           '</host:chkData>\n'
                                           '</resData>\n'
                                           '<trID>\n'
                                           '<clTRID>cc7d1dba-2c89-4934-9cd2-688f14aafc8c</clTRID>\n'
                                           '<svTRID>CIRA-000071511943-0000000003</svTRID>\n'
                                           '</trID>\n'
                                           '</response>',
                           'reason': None,
                           'repository_object_id': None,
                           'result_data': {'0qx.test-3gudmj2badfgwhaubrm8douuldtkz4.co.nz': {'avail': False,
                                                                                             'reason': 'Selected '
                                                                                                       'host '
                                                                                                       'is '
                                                                                                       'not '
                                                                                                       'available'},
                                           'test1.host.nz': {'avail': True, 'reason': None}},
                           'server_transaction_id': 'CIRA-000071511943-0000000003'})
        host.execute = MagicMock(return_value=expected_result)

        result = host.check(['0qx.test-3gudmj2badfgwhaubrm8douuldtkz4.co.nz', 'itest1.host.nz'])

        self.assertEqual(result, expected_result)

    def test_info_unsuccessful(self) -> None:
        epp_communicator = MagicMock(EppCommunicator)
        host = Host(epp_communicator)
        expected_result = \
            EppResultData(**{'code': 2000, 'message': "Command completed unsuccessfully",
                             'reason': None, 'raw_response': "response", 'result_data': None})
        host.execute = MagicMock(return_value=expected_result)

        result = host.info('host.internet.nz')

        self.assertEqual(result, expected_result)

    def test_check_dry_run(self) -> None:
        epp_communicator = MagicMock(EppCommunicator)
        host = Host(epp_communicator)
        expected_result = EppResultData(
            code=1000,
            message="Dry run",
            reason=None,
            raw_response="<host:check/>",
            result_data=None,
            dry_run=True,
        )
        host.execute = MagicMock(return_value=expected_result)
        result = host.check(['test.host.nz'])
        self.assertEqual(result, expected_result)

    def test_check_uses_parsed_xml_directly(self) -> None:
        """Verify host.check re-uses result.parsed_xml directly."""
        epp_communicator = MagicMock(EppCommunicator)
        host = Host(epp_communicator)
        mock_parsed = MagicMock()
        mock_cd = MagicMock()
        mock_name = MagicMock()
        mock_name.text = "ns1.example.nz"
        mock_name.get.return_value = "1"
        mock_cd.find.side_effect = lambda tag, *args, **kwargs: mock_name if tag == "name" else None
        mock_parsed.find.return_value = None
        mock_parsed.find_all.return_value = [mock_cd]

        execute_result = EppResultData(
            code=1000,
            message="Command completed successfully",
            reason=None,
            raw_response="<dummy/>",
            result_data=None,
            dry_run=False,
            parsed_xml=mock_parsed,
        )
        host.execute = MagicMock(return_value=execute_result)
        result = host.check(["ns1.example.nz"])
        mock_parsed.find_all.assert_called_with("cd")
        self.assertEqual(
            result["result_data"], {"ns1.example.nz": {"avail": True, "reason": None}}
        )

    def test_check_unavailable_without_reason(self) -> None:
        """RFC 5732 §3.1.1: verify host.check handles avail="0" without optional <reason>."""
        epp_communicator = MagicMock(EppCommunicator)
        host = Host(epp_communicator)
        xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><resData>'
            '<host:chkData xmlns:host="urn:ietf:params:xml:ns:host-1.0">'
            '<host:cd><host:name avail="0">ns1.taken.nz</host:name></host:cd>'
            '</host:chkData>'
            '</resData></response>'
        )
        execute_result = EppResultData(
            code=1000,
            message="Command completed successfully",
            reason=None,
            raw_response=xml,
            result_data=None,
            dry_run=False,
            parsed_xml=BeautifulSoup(xml, "xml"),
        )
        host.execute = MagicMock(return_value=execute_result)
        result = host.check(["ns1.taken.nz"])
        self.assertEqual(
            result["result_data"],
            {"ns1.taken.nz": {"avail": False, "reason": None}},
        )

    def test_check_ignores_extension_cd_and_missing_name(self) -> None:
        """Verify host.check scopes to <resData>/<chkData> and ignores extension <cd> or missing <name>."""
        epp_communicator = MagicMock(EppCommunicator)
        host = Host(epp_communicator)
        xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><resData>'
            '<host:chkData xmlns:host="urn:ietf:params:xml:ns:host-1.0">'
            '<host:cd><host:name avail="1">ns1.available.nz</host:name></host:cd>'
            '<host:cd><host:reason>malformed-without-name</host:reason></host:cd>'
            '</host:chkData>'
            '</resData>'
            '<extension>'
            '<ext:chkData xmlns:ext="urn:ietf:params:xml:ns:ext-1.0">'
            '<ext:cd><ext:objID>ns1.available.nz</ext:objID></ext:cd>'
            '</ext:chkData>'
            '</extension>'
            '</response></epp>'
        )
        execute_result = EppResultData(
            code=1000,
            message="Command completed successfully",
            reason=None,
            raw_response=xml,
            result_data=None,
            dry_run=False,
            parsed_xml=BeautifulSoup(xml, "xml"),
        )
        host.execute = MagicMock(return_value=execute_result)
        result = host.check(["ns1.available.nz"])
        self.assertEqual(
            result["result_data"],
            {"ns1.available.nz": {"avail": True, "reason": None}},
        )

    def test_info_minimal(self) -> None:
        """Verify host.info parses minimal host info without crDate/crID/addr without error."""
        epp_communicator = MagicMock(EppCommunicator)
        host = Host(epp_communicator)
        xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><resData>'
            '<host:infData xmlns:host="urn:ietf:params:xml:ns:host-1.0">'
            '<host:name>ns1.example.nz</host:name>'
            '<host:roid>NS1-INZ</host:roid>'
            '<host:status s="ok"/>'
            '<host:clID>ClientA</host:clID>'
            '</host:infData>'
            '</resData></response>'
        )
        execute_result = EppResultData(
            code=1000,
            message="Command completed successfully",
            reason=None,
            raw_response=xml,
            result_data=None,
            dry_run=False,
            parsed_xml=BeautifulSoup(xml, "xml"),
        )
        host.execute = MagicMock(return_value=execute_result)
        result = host.info("ns1.example.nz")
        self.assertIsNotNone(result["result_data"])
        self.assertEqual(result["result_data"].host_name, "ns1.example.nz")
        self.assertEqual(result["result_data"].status, ["ok"])
        self.assertIsNone(result["result_data"].address)
        self.assertIsNone(result["result_data"].create_date)
        self.assertIsNone(result["result_data"].create_client_id)

    def test_info_uses_parsed_xml_directly(self) -> None:
        """Verify host.info re-uses result.parsed_xml directly."""
        epp_communicator = MagicMock(EppCommunicator)
        host = Host(epp_communicator)
        mock_parsed = MagicMock()
        mock_name = MagicMock(text="ns1.example.nz")
        mock_addr = MagicMock(text="192.0.2.1")
        mock_addr.get.return_value = "v4"

        mock_parsed.find.side_effect = lambda tag, *args, **kwargs: {
            "name": mock_name,
            "crDate": MagicMock(text="2023-01-01T00:00:00Z"),
            "crID": MagicMock(text="ClientY"),
            "addr": mock_addr,
        }.get(tag, None)
        mock_parsed.find_all.side_effect = lambda tag, *args, **kwargs: {
            "status": [],
            "addr": [mock_addr],
        }.get(tag, [])

        execute_result = EppResultData(
            code=1000,
            message="Command completed successfully",
            reason=None,
            raw_response="<dummy/>",
            result_data=None,
            dry_run=False,
            parsed_xml=mock_parsed,
        )
        host.execute = MagicMock(return_value=execute_result)
        result = host.info("ns1.example.nz")
        self.assertEqual(result.result_data.host_name, "ns1.example.nz")
        self.assertEqual(result.result_data.address[0].address, "192.0.2.1")

    def test_info_dry_run(self) -> None:
        epp_communicator = MagicMock(EppCommunicator)
        host = Host(epp_communicator)
        expected_result = EppResultData(
            code=1000,
            message="Dry run",
            reason=None,
            raw_response="<host:info/>",
            result_data=None,
            dry_run=True,
        )
        host.execute = MagicMock(return_value=expected_result)
        result = host.info('host.internet.nz')
        self.assertEqual(result, expected_result)

    def test_info(self) -> None:
        epp_communicator = MagicMock(EppCommunicator)
        host = Host(epp_communicator)
        execute_result = (
            EppResultData(**{'client_transaction_id': 'fecb12df-bc07-4acf-bbc8-e2c5326f63e8',
                             'code': 1000,
                             'message': 'Command completed successfully',
                             'raw_response': '<response>\n'
                                             '<result code="1000">\n'
                                             '<msg>Command completed successfully</msg>\n'
                                             '</result>\n'
                                             '<resData>\n'
                                             '<host:infData>\n'
                                             '<host:name>0qx.test-3gudmj2badfgwhaubrm8douuldtkz4.co.nz</host:name>\n'
                                             '<host:roid>12313305-INZ</host:roid>\n'
                                             '<host:status s="linked"/>\n'
                                             '<host:addr ip="v4">192.1.2.3</host:addr>\n'
                                             '<host:addr '
                                             'ip="v6">2620:0:1009:3:7426:52dc:b8c1:51b2</host:addr>\n'
                                             '<host:clID>163</host:clID>\n'
                                             '<host:crID>163</host:crID>\n'
                                             '<host:crDate>2023-05-27T08:06:36.407Z</host:crDate>\n'
                                             '<host:upID>CIRA_RAR_1</host:upID>\n'
                                             '<host:upDate>2023-05-27T08:09:49.271Z</host:upDate>\n'
                                             '</host:infData>\n'
                                             '</resData>\n'
                                             '<trID>\n'
                                             '<clTRID>fecb12df-bc07-4acf-bbc8-e2c5326f63e8</clTRID>\n'
                                             '<svTRID>CIRA-000073271502-0000000003</svTRID>\n'
                                             '</trID>\n'
                                             '</response>',
                             'reason': None,
                             'repository_object_id': '12313305-INZ',
                             'server_transaction_id': 'CIRA-000073271502-0000000003',
                             'result_data': None}))

        expected_result = (
            EppResultData(**{'client_transaction_id': 'fecb12df-bc07-4acf-bbc8-e2c5326f63e8',
                             'code': 1000,
                             'message': 'Command completed successfully',
                             'raw_response': '<response>\n'
                                             '<result code="1000">\n'
                                             '<msg>Command completed successfully</msg>\n'
                                             '</result>\n'
                                             '<resData>\n'
                                             '<host:infData>\n'
                                             '<host:name>0qx.test-3gudmj2badfgwhaubrm8douuldtkz4.co.nz</host:name>\n'
                                             '<host:roid>12313305-INZ</host:roid>\n'
                                             '<host:status s="linked"/>\n'
                                             '<host:addr ip="v4">192.1.2.3</host:addr>\n'
                                             '<host:addr '
                                             'ip="v6">2620:0:1009:3:7426:52dc:b8c1:51b2</host:addr>\n'
                                             '<host:clID>163</host:clID>\n'
                                             '<host:crID>163</host:crID>\n'
                                             '<host:crDate>2023-05-27T08:06:36.407Z</host:crDate>\n'
                                             '<host:upID>CIRA_RAR_1</host:upID>\n'
                                             '<host:upDate>2023-05-27T08:09:49.271Z</host:upDate>\n'
                                             '</host:infData>\n'
                                             '</resData>\n'
                                             '<trID>\n'
                                             '<clTRID>fecb12df-bc07-4acf-bbc8-e2c5326f63e8</clTRID>\n'
                                             '<svTRID>CIRA-000073271502-0000000003</svTRID>\n'
                                             '</trID>\n'
                                             '</response>',
                             'reason': None,
                             'repository_object_id': '12313305-INZ',
                             'result_data': HostData(host_name='0qx.test-3gudmj2badfgwhaubrm8douuldtkz4.co.nz',
                                                     status=['linked'],
                                                     address=[IPAddressData(address='192.1.2.3', ip='v4'),
                                                              IPAddressData(address='2620:0:1009:3:7426:52dc:b8c1:51b2',
                                                                            ip='v6')],
                                                     create_date='2023-05-27T08:06:36.407Z',
                                                     create_client_id='163',
                                                     update_client_id='CIRA_RAR_1',
                                                     update_date='2023-05-27T08:09:49.271Z'),
                             'server_transaction_id': 'CIRA-000073271502-0000000003'}))

        host.execute = MagicMock(return_value=execute_result)

        result = host.info('0qx.test-3gudmj2badfgwhaubrm8douuldtkz4.co.nz')

        self.assertEqual(result, expected_result)

    def test_create(self) -> None:
        expected_result = (
            EppResultData(**{'client_transaction_id': 'b4450b14-4115-4185-8615-b77f7ad85dab',
                             'code': 1000,
                             'message': 'Command completed successfully',
                             'raw_response': '<response>\n'
                                             '<result code="1000">\n'
                                             '<msg>Command completed successfully</msg>\n'
                                             '</result>\n'
                                             '<resData>\n'
                                             '<host:creData>\n'
                                             '<host:name>host.inz.nz</host:name>\n'
                                             '<host:crDate>2023-06-22T00:08:32.739Z</host:crDate>\n'
                                             '</host:creData>\n'
                                             '</resData>\n'
                                             '<trID>\n'
                                             '<clTRID>b4450b14-4115-4185-8615-b77f7ad85dab</clTRID>\n'
                                             '<svTRID>CIRA-000074059948-0000000003</svTRID>\n'
                                             '</trID>\n'
                                             '</response>',
                             'reason': None,
                             'repository_object_id': None,
                             'server_transaction_id': 'CIRA-000074059948-0000000003',
                             'result_data': None}))

        create_params = HostData(host_name='host.inz.nz', address=[IPAddressData(address='192.168.1.100', ip='v4'),
                                                                   IPAddressData(address='192.168.1.200', ip='v4')])
        epp_communicator = MagicMock(EppCommunicator)
        host = Host(epp_communicator)
        host.execute = MagicMock(return_value=expected_result)

        result = host.create(create_params)

        self.assertEqual(result, expected_result)

    def test_delete(self) -> None:
        expected_result = (
            EppResultData(**{'client_transaction_id': 'b9c0c77d-b2d9-47c7-9edb-b4d4988c2e7d',
                             'code': 1000,
                             'message': 'Command completed successfully',
                             'raw_response': '<response>\n'
                                             '<result code="1000">\n'
                                             '<msg>Command completed successfully</msg>\n'
                                             '</result>\n'
                                             '<trID>\n'
                                             '<clTRID>b9c0c77d-b2d9-47c7-9edb-b4d4988c2e7d</clTRID>\n'
                                             '<svTRID>CIRA-000064688525-0000000004</svTRID>\n'
                                             '</trID>\n'
                                             '</response>',
                             'reason': None,
                             'repository_object_id': None,
                             'server_transaction_id': 'CIRA-000064688525-0000000004',
                             'result_data': None}))

        epp_communicator = MagicMock(EppCommunicator)
        host = Host(epp_communicator)
        host.execute = MagicMock(return_value=expected_result)

        result = host.delete('host.internet.nz')

        self.assertEqual(result, expected_result)

    def test_update(self) -> None:
        expected_result = (
            EppResultData(**{'client_transaction_id': '826aa351-2207-4582-846d-7839630f9c4f',
                             'code': 1000,
                             'message': 'Command completed successfully',
                             'raw_response': '<response>\n'
                                             '<result code="1000">\n'
                                             '<msg>Command completed successfully</msg>\n'
                                             '</result>\n'
                                             '<trID>\n'
                                             '<clTRID>826aa351-2207-4582-846d-7839630f9c4f</clTRID>\n'
                                             '<svTRID>CIRA-000077350909-0000000003</svTRID>\n'
                                             '</trID>\n'
                                             '</response>',
                             'reason': None,
                             'repository_object_id': None,
                             'server_transaction_id': 'CIRA-000077350909-0000000003',
                             'result_data': None}))

        epp_communicator = MagicMock(EppCommunicator)
        host = Host(epp_communicator)
        host.execute = MagicMock(return_value=expected_result)

        result = host.update(host_name='host.internet.nz',
                             remove_ip_address=[IPAddressData(address='192.168.1.10', ip='v4')],
                             add_ip_address=[IPAddressData(address='192.168.1.20', ip='v4')],
                             new_host_name='new-host.internet.nz')

        self.assertEqual(result, expected_result)

    def test_host_data_create_client_id(self) -> None:
        """HostData create_client_id field."""
        data = HostData(host_name="ns1.example.com", create_client_id="client123")
        self.assertEqual(data.create_client_id, "client123")

    def test_host_data_optional_fields_default_to_none(self) -> None:
        """HostData optional fields default to None, not "" (API review 2.2)."""
        data = HostData(host_name="ns1.example.nz")
        for field in ("create_date", "create_client_id", "update_client_id", "update_date"):
            self.assertIsNone(getattr(data, field), field)

    def test_info_missing_name_raises(self) -> None:
        """A response without the mandatory <host:name> (RFC 5732 §3.1.2) raises ValueError."""
        host = Host(MagicMock(EppCommunicator))
        xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0"><response><resData>'
            '<host:infData xmlns:host="urn:ietf:params:xml:ns:host-1.0">'
            '<host:roid>NS1-INZ</host:roid>'
            '</host:infData></resData></response></epp>'
        )
        host.execute = MagicMock(return_value=EppResultData(
            code=1000, message="Command completed successfully", reason=None,
            raw_response=xml, result_data=None, dry_run=False,
            parsed_xml=BeautifulSoup(xml, "xml"),
        ))
        # <host:name> is mandatory in infData; its absence is a malformed
        # registry response and must not silently produce a None/"" name.
        with self.assertRaisesRegex(EppMalformedResponseException, "<host:name>") as ctx:
            host.info("ns1.example.nz")
        self.assertIs(ctx.exception.result, host.execute.return_value)
        self.assertIsInstance(ctx.exception, ValueError)

    def test_info_empty_name_raises(self) -> None:
        """An empty <host:name/> is malformed and raises."""
        host = Host(MagicMock(EppCommunicator))
        xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0"><response><resData>'
            '<host:infData xmlns:host="urn:ietf:params:xml:ns:host-1.0">'
            '<host:name/><host:roid>NS1-INZ</host:roid>'
            '</host:infData></resData></response></epp>'
        )
        host.execute = MagicMock(return_value=EppResultData(
            code=1000, message="Command completed successfully", reason=None,
            raw_response=xml, result_data=None, dry_run=False,
            parsed_xml=BeautifulSoup(xml, "xml"),
        ))
        with self.assertRaises(EppMalformedResponseException):
            host.info("ns1.example.nz")
