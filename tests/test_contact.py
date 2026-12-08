"""
Contact unit tests
"""

import unittest
from unittest.mock import MagicMock, patch
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup

from pyepp.contact import (
    ContactData,
    PostalInfoData,
    PostalInfoTypeEnum,
    AddressData,
    Contact,
)
from pyepp.epp import EppCommunicator, EppMalformedResponseException, EppResultData


class ContactTest(unittest.TestCase):
    """
    Contact unit tests
    """

    def setUp(self) -> None:
        self.maxDiff = None

    def test_data_to_dict(self) -> None:
        data = ContactData(
            id="id",
            status=["status1", "status2"],
            create_date="create_date",
            create_client_id="create_client_id",
            sponsoring_client_id="sponsoring_client_id",
            update_client_id="update_client_id",
            update_date="update_date",
            postal_info=PostalInfoData(
                name="name",
                organization="organization",
                address=AddressData(
                    street_1="street_1",
                    street_2="street_2",
                    street_3="street_3",
                    city="city",
                    province="province",
                    postal_code="postal_code",
                    country_code="country_code",
                ),
            ),
            phone="phone",
            fax="fax",
            email="email",
            password="",
        )

        expected_result = {
            "id": "id",
            "status": ["status1", "status2"],
            "create_date": "create_date",
            "create_client_id": "create_client_id",
            "sponsoring_client_id": "sponsoring_client_id",
            "update_client_id": "update_client_id",
            "update_date": "update_date",
            "name": "name",
            "organization": "organization",
            "street_1": "street_1",
            "street_2": "street_2",
            "street_3": "street_3",
            "city": "city",
            "province": "province",
            "postal_code": "postal_code",
            "country_code": "country_code",
            "phone": "phone",
            "fax": "fax",
            "email": "email",
            "password": "",
            "type": "loc",
            "privacy": None,
        }

        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)

        result = contact._data_to_dict(data)
        self.assertDictEqual(result, expected_result)

    def test_data_to_dict_without_postal_info(self) -> None:
        data = ContactData(
            id="id",
            email="email",
            postal_info=None,
        )

        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)

        result = contact._data_to_dict(data)

        expected_result = {
            "id": "id",
            "status": None,
            # Optional fields now default to None instead of "" (API review 2.2):
            # "not provided" is distinguishable from an explicit empty string.
            "create_date": None,
            "create_client_id": None,
            "sponsoring_client_id": None,
            "update_client_id": None,
            "update_date": None,
            "phone": None,
            "fax": None,
            "email": "email",
            "password": None,
            "privacy": None,
        }
        self.assertDictEqual(result, expected_result)

    def test_check_unsuccessful(self) -> None:
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        expected_result = EppResultData(
            **{
                "code": 2000,
                "message": "Command completed unsuccessfully",
                "reason": None,
                "raw_response": "response",
                "result_data": None,
            }
        )
        contact.execute = MagicMock(return_value=expected_result)

        result = contact.check(["contact1"])

        self.assertEqual(result, expected_result)

    def test_check(self) -> None:
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        expected_result = EppResultData(
            **{
                "client_transaction_id": "eccb044f-a80f-4db3-a918-988f1ac918e3",
                "code": 1000,
                "message": "Command completed successfully",
                "raw_response": "<response>\n"
                '<result code="1000">\n'
                "<msg>Command completed successfully</msg>\n"
                "</result>\n"
                "<resData>\n"
                "<contact:chkData>\n"
                "<contact:cd>\n"
                '<contact:id avail="true">contact1</contact:id>\n'
                "</contact:cd>\n"
                "</contact:chkData>\n"
                "</resData>\n"
                "<trID>\n"
                "<clTRID>eccb044f-a80f-4db3-a918-988f1ac918e3</clTRID>\n"
                "<svTRID>CIRA-000062206323-0000000003</svTRID>\n"
                "</trID>\n"
                "</response>",
                "reason": None,
                "repository_object_id": None,
                "result_data": {
                    "contact1": {"avail": True, "reason": None},
                    "contact2": {
                        "avail": False,
                        "reason": "Selected contact ID is not " "available",
                    },
                },
                "server_transaction_id": "CIRA-000062206323-0000000003",
            }
        )

        contact.execute = MagicMock(return_value=expected_result)

        result = contact.check(["contact1", "contact2"])

        self.assertEqual(result, expected_result)

    def test_info_unsuccessful(self) -> None:
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        expected_result = EppResultData(
            **{
                "code": 2000,
                "message": "Command completed unsuccessfully",
                "reason": None,
                "raw_response": "response",
                "result_data": None,
            }
        )
        contact.execute = MagicMock(return_value=expected_result)

        result = contact.info("contact1")

        self.assertEqual(result, expected_result)

    def test_check_dry_run(self) -> None:
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        expected_result = EppResultData(
            code=1000,
            message="Dry run",
            reason=None,
            raw_response="<contact:check/>",
            result_data=None,
            dry_run=True,
        )
        contact.execute = MagicMock(return_value=expected_result)
        result = contact.check(["contact1"])
        self.assertEqual(result, expected_result)

    def test_check_uses_parsed_xml_directly(self) -> None:
        """Verify contact.check re-uses result.parsed_xml directly."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        mock_parsed = MagicMock()
        mock_cd = MagicMock()
        mock_id = MagicMock()
        mock_id.text = "c1"
        mock_id.get.return_value = "1"
        mock_cd.find.side_effect = lambda tag, *args, **kwargs: mock_id if tag == "id" else None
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
        contact.execute = MagicMock(return_value=execute_result)
        result = contact.check(["c1"])
        mock_parsed.find_all.assert_called_with("cd")
        self.assertEqual(result.result_data, {"c1": {"avail": True, "reason": None}})

    def test_check_unavailable_without_reason(self) -> None:
        """RFC 5733 §3.1.1: verify contact.check handles avail="0" without optional <reason>."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><resData>'
            '<contact:chkData xmlns:contact="urn:ietf:params:xml:ns:contact-1.0">'
            '<contact:cd><contact:id avail="0">taken-contact</contact:id></contact:cd>'
            '</contact:chkData>'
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
        contact.execute = MagicMock(return_value=execute_result)
        result = contact.check(["taken-contact"])
        self.assertEqual(
            result.result_data,
            {"taken-contact": {"avail": False, "reason": None}},
        )

    def test_info_redacted_contact(self) -> None:
        """Verify contact.info parses GDPR/redacted contacts without AttributeError."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        # Redacted contact XML: missing crDate, crID, postalInfo, email, etc.
        xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><resData>'
            '<contact:infData xmlns:contact="urn:ietf:params:xml:ns:contact-1.0">'
            '<contact:id>redacted-contact-1</contact:id>'
            '<contact:roid>999999-INZ</contact:roid>'
            '<contact:status s="ok"/>'
            '<contact:clID>ClientA</contact:clID>'
            '</contact:infData>'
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
        contact.execute = MagicMock(return_value=execute_result)
        result = contact.info("redacted-contact-1")
        self.assertIsNotNone(result.result_data)
        self.assertEqual(result.result_data.id, "redacted-contact-1")
        self.assertEqual(result.result_data.status, ["ok"])
        self.assertEqual(result.result_data.sponsoring_client_id, "ClientA")
        self.assertIsNone(result.result_data.postal_info)
        self.assertIsNone(result.result_data.email)
        self.assertIsNone(result.result_data.create_date)
        self.assertIsNone(result.result_data.create_client_id)

    def test_info_multiple_postal_info_does_not_collide(self) -> None:
        """Verify contact.info scopes streets to the first postalInfo and does not merge loc & int."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><resData>'
            '<contact:infData xmlns:contact="urn:ietf:params:xml:ns:contact-1.0">'
            '<contact:id>multi-postal</contact:id>'
            '<contact:status s="ok"/>'
            '<contact:postalInfo type="loc">'
            '<contact:name>Local Person</contact:name>'
            '<contact:addr>'
            '<contact:street>123 Local Street</contact:street>'
            '<contact:city>Wellington</contact:city>'
            '<contact:cc>NZ</contact:cc>'
            '</contact:addr>'
            '</contact:postalInfo>'
            '<contact:postalInfo type="int">'
            '<contact:name>International Person</contact:name>'
            '<contact:addr>'
            '<contact:street>456 International Ave</contact:street>'
            '<contact:city>New York</contact:city>'
            '<contact:cc>US</contact:cc>'
            '</contact:addr>'
            '</contact:postalInfo>'
            '<contact:email>test@example.com</contact:email>'
            '<contact:clID>ClientA</contact:clID>'
            '</contact:infData>'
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
        contact.execute = MagicMock(return_value=execute_result)
        result = contact.info("multi-postal")
        postal = result.result_data.postal_info
        self.assertIsNotNone(postal)
        self.assertEqual(postal.name, "Local Person")
        self.assertEqual(postal.type, "loc")
        self.assertEqual(postal.address.street_1, "123 Local Street")
        # Ensure 456 International Ave was NOT added as street_2
        self.assertIsNone(postal.address.street_2)
        self.assertEqual(postal.address.city, "Wellington")
        self.assertEqual(postal.address.country_code, "NZ")

        additional = result.result_data.additional_postal_info
        self.assertIsNotNone(additional)
        self.assertEqual(additional.name, "International Person")
        self.assertEqual(additional.type, "int")
        self.assertEqual(additional.address.street_1, "456 International Ave")
        self.assertIsNone(additional.address.street_2)
        self.assertEqual(additional.address.city, "New York")
        self.assertEqual(additional.address.country_code, "US")

    def test_info_uses_parsed_xml_directly(self) -> None:
        """Verify contact.info re-uses result.parsed_xml directly."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        mock_parsed = MagicMock()
        mock_postal = MagicMock()
        mock_postal.get.return_value = "loc"
        mock_addr = MagicMock()
        mock_addr.find_all.return_value = []
        mock_addr.find.side_effect = lambda tag, *args, **kwargs: {
            "city": MagicMock(text="Dulles"),
            "cc": MagicMock(text="US"),
        }.get(tag, None)
        mock_postal.find.side_effect = lambda tag, *args, **kwargs: {
            "name": MagicMock(text="John Doe"),
            "addr": mock_addr,
        }.get(tag, None)

        mock_parsed.find.side_effect = lambda tag, *args, **kwargs: {
            "id": MagicMock(text="sh8014"),
            "crDate": MagicMock(text="2023-01-01T00:00:00Z"),
            "crID": MagicMock(text="ClientY"),
            "clID": MagicMock(text="ClientX"),
            "postalInfo": mock_postal,
            "email": MagicMock(text="jdoe@example.com"),
        }.get(tag, None)
        mock_parsed.find_all.return_value = []

        execute_result = EppResultData(
            code=1000,
            message="Command completed successfully",
            reason=None,
            raw_response="<dummy/>",
            result_data=None,
            dry_run=False,
            parsed_xml=mock_parsed,
        )
        contact.execute = MagicMock(return_value=execute_result)
        result = contact.info("sh8014")
        self.assertEqual(result.result_data.id, "sh8014")
        self.assertEqual(result.result_data.email, "jdoe@example.com")
        self.assertEqual(result.result_data.postal_info.name, "John Doe")
        self.assertEqual(result.result_data.postal_info.address.city, "Dulles")
        self.assertEqual(result.result_data.postal_info.address.country_code, "US")

    def test_check_ignores_extension_cd_and_missing_id(self) -> None:
        """Verify contact.check scopes to <resData>/<chkData> and ignores extension <cd> or missing <id>."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><resData>'
            '<contact:chkData xmlns:contact="urn:ietf:params:xml:ns:contact-1.0">'
            '<contact:cd><contact:id avail="1">valid-contact</contact:id></contact:cd>'
            '<contact:cd><contact:reason>malformed-without-id</contact:reason></contact:cd>'
            '</contact:chkData>'
            '</resData>'
            '<extension>'
            '<ext:chkData xmlns:ext="urn:ietf:params:xml:ns:ext-1.0">'
            '<ext:cd><ext:objID>valid-contact</ext:objID></ext:cd>'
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
        contact.execute = MagicMock(return_value=execute_result)
        result = contact.check(["valid-contact"])
        self.assertEqual(
            result.result_data,
            {"valid-contact": {"avail": True, "reason": None}},
        )

    def test_info_disclose_tags_do_not_bleed_into_omitted_fields_and_postal_without_addr(self) -> None:
        """Verify <contact:disclose> child tags do not populate omitted phone/fax/email as '' and postalInfo without addr works."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">'
            '<response><resData>'
            '<contact:infData xmlns:contact="urn:ietf:params:xml:ns:contact-1.0">'
            '<contact:id>disclose-no-bleed</contact:id>'
            '<contact:status s="ok"/>'
            '<contact:postalInfo type="">'
            '<contact:name>Redacted Address Contact</contact:name>'
            '</contact:postalInfo>'
            '<contact:clID>ClientA</contact:clID>'
            '<contact:disclose flag="0">'
            '<contact:voice/>'
            '<contact:fax/>'
            '<contact:email/>'
            '</contact:disclose>'
            '</contact:infData>'
            '</resData></response></epp>'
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
        contact.execute = MagicMock(return_value=execute_result)
        result = contact.info("disclose-no-bleed")
        self.assertIsNone(result.result_data.phone)
        self.assertIsNone(result.result_data.fax)
        self.assertIsNone(result.result_data.email)
        self.assertEqual(result.result_data.privacy, ["voice", "fax", "email"])
        self.assertIsNotNone(result.result_data.postal_info)
        self.assertEqual(result.result_data.postal_info.name, "Redacted Address Contact")
        self.assertEqual(result.result_data.postal_info.type, "loc")
        self.assertIsNone(result.result_data.postal_info.address)

    def test_info_dry_run(self) -> None:
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        expected_result = EppResultData(
            code=1000,
            message="Dry run",
            reason=None,
            raw_response="<contact:info/>",
            result_data=None,
            dry_run=True,
        )
        contact.execute = MagicMock(return_value=expected_result)
        result = contact.info("contact1")
        self.assertEqual(result, expected_result)

    def test_info(self) -> None:
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        execute_result = EppResultData(
            **{
                "client_transaction_id": "5123c3d4-79ce-4d87-ad7b-d234eb992474",
                "code": 1000,
                "message": "Command completed successfully",
                "raw_response": "<response>\n"
                '<result code="1000">\n'
                "<msg>Command completed successfully</msg>\n"
                "</result>\n"
                "<resData>\n"
                "<contact:infData>\n"
                "<contact:id>inz-contact-1</contact:id>\n"
                "<contact:roid>9175701-INZ</contact:roid>\n"
                '<contact:status s="linked"/>\n'
                '<contact:postalInfo type="loc">\n'
                "<contact:name>inz</contact:name>\n"
                "<contact:addr>\n"
                "<contact:street>18 test street</contact:street>\n"
                "<contact:city>Wellington</contact:city>\n"
                "<contact:cc>NZ</contact:cc>\n"
                "</contact:addr>\n"
                "</contact:postalInfo>\n"
                "<contact:email>inz@internet.net.nz</contact:email>\n"
                "<contact:clID>933</contact:clID>\n"
                "<contact:crID>933</contact:crID>\n"
                "<contact:crDate>2023-02-23T02:59:16.784Z</contact:crDate>\n"
                "<contact:upID>CIRA_RAR_1</contact:upID>\n"
                "<contact:upDate>2023-02-23T21:59:01.021Z</contact:upDate>\n"
                "<contact:authInfo>\n"
                "<contact:pw>PassWord</contact:pw>\n"
                "</contact:authInfo>\n"
                "</contact:infData>\n"
                "</resData>\n"
                "<trID>\n"
                "<clTRID>5123c3d4-79ce-4d87-ad7b-d234eb992474</clTRID>\n"
                "<svTRID>CIRA-000062211375-0000000003</svTRID>\n"
                "</trID>\n"
                "</response>",
                "reason": None,
                "repository_object_id": "9175701-INZ",
                "server_transaction_id": "CIRA-000062211375-0000000003",
                "result_data": None,
            }
        )

        expected_result = EppResultData(
            **{
                "client_transaction_id": "5123c3d4-79ce-4d87-ad7b-d234eb992474",
                "code": 1000,
                "message": "Command completed successfully",
                "raw_response": "<response>\n"
                '<result code="1000">\n'
                "<msg>Command completed successfully</msg>\n"
                "</result>\n"
                "<resData>\n"
                "<contact:infData>\n"
                "<contact:id>inz-contact-1</contact:id>\n"
                "<contact:roid>9175701-INZ</contact:roid>\n"
                '<contact:status s="linked"/>\n'
                '<contact:postalInfo type="loc">\n'
                "<contact:name>inz</contact:name>\n"
                "<contact:addr>\n"
                "<contact:street>18 test street</contact:street>\n"
                "<contact:city>Wellington</contact:city>\n"
                "<contact:cc>NZ</contact:cc>\n"
                "</contact:addr>\n"
                "</contact:postalInfo>\n"
                "<contact:email>inz@internet.net.nz</contact:email>\n"
                "<contact:clID>933</contact:clID>\n"
                "<contact:crID>933</contact:crID>\n"
                "<contact:crDate>2023-02-23T02:59:16.784Z</contact:crDate>\n"
                "<contact:upID>CIRA_RAR_1</contact:upID>\n"
                "<contact:upDate>2023-02-23T21:59:01.021Z</contact:upDate>\n"
                "<contact:authInfo>\n"
                "<contact:pw>PassWord</contact:pw>\n"
                "</contact:authInfo>\n"
                "</contact:infData>\n"
                "</resData>\n"
                "<trID>\n"
                "<clTRID>5123c3d4-79ce-4d87-ad7b-d234eb992474</clTRID>\n"
                "<svTRID>CIRA-000062211375-0000000003</svTRID>\n"
                "</trID>\n"
                "</response>",
                "reason": None,
                "repository_object_id": "9175701-INZ",
                "result_data": ContactData(
                    id="inz-contact-1",
                    email="inz@internet.net.nz",
                    postal_info=PostalInfoData(
                        **{
                            "address": AddressData(
                                **{
                                    "city": "Wellington",
                                    "country_code": "NZ",
                                    "postal_code": None,
                                    "province": None,
                                    "street_1": "18 test street",
                                    "street_2": None,
                                    "street_3": None,
                                }
                            ),
                            "name": "inz",
                            "organization": None,
                        }
                    ),
                    status=["linked"],
                    phone=None,
                    fax=None,
                    password="PassWord",
                    create_date="2023-02-23T02:59:16.784Z",
                    create_client_id="933",
                    sponsoring_client_id="933",
                    update_client_id="CIRA_RAR_1",
                    update_date="2023-02-23T21:59:01.021Z",
                ),
                "server_transaction_id": "CIRA-000062211375-0000000003",
            }
        )

        contact.execute = MagicMock(return_value=execute_result)

        result = contact.info("inz-contact-1")

        self.assertEqual(result, expected_result)

    def test_info_parses_multiple_statuses_and_fallback(self) -> None:
        """Verify contact.info extracts multiple 's' attributes and falls back to text if 's' is missing."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        raw_xml = (
            "<response>\n"
            '<result code="1000">\n'
            "<msg>Command completed successfully</msg>\n"
            "</result>\n"
            "<resData>\n"
            "<contact:infData>\n"
            "<contact:id>sh8013</contact:id>\n"
            "<contact:roid>SH8013-REP</contact:roid>\n"
            '<contact:status s="linked"/>\n'
            '<contact:status s="clientDeleteProhibited"/>\n'
            "<contact:status>customStatus</contact:status>\n"
            '<contact:postalInfo type="loc">\n'
            "<contact:name>John Doe</contact:name>\n"
            "<contact:addr>\n"
            "<contact:street>123 Main St</contact:street>\n"
            "<contact:city>Wellington</contact:city>\n"
            "<contact:cc>NZ</contact:cc>\n"
            "</contact:addr>\n"
            "</contact:postalInfo>\n"
            "<contact:email>jdoe@example.nz</contact:email>\n"
            "<contact:clID>ClientY</contact:clID>\n"
            "<contact:crID>ClientX</contact:crID>\n"
            "<contact:crDate>2023-01-01T00:00:00.000Z</contact:crDate>\n"
            "</contact:infData>\n"
            "</resData>\n"
            "<trID>\n"
            "<clTRID>ABC-123</clTRID>\n"
            "<svTRID>SRV-456</svTRID>\n"
            "</trID>\n"
            "</response>"
        )
        execute_result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response=raw_xml,
            client_transaction_id="ABC-123",
            server_transaction_id="SRV-456",
            result_data=None,
        )
        contact.execute = MagicMock(return_value=execute_result)
        result = contact.info("sh8013")
        self.assertEqual(
            result.result_data.status,
            ["linked", "clientDeleteProhibited", "customStatus"],
        )

    def test_create(self) -> None:
        expected_result = EppResultData(
            **{
                "client_transaction_id": "caae2895-fe01-4f1c-a892-115b17315acc",
                "code": 1000,
                "message": "Command completed successfully",
                "raw_response": "<response>\n"
                '<result code="1000">\n'
                "<msg>Command completed successfully</msg>\n"
                "</result>\n"
                "<resData>\n"
                "<contact:creData>\n"
                "<contact:id>inz-contact-1</contact:id>\n"
                "<contact:crDate>2023-04-26T23:06:11.894Z</contact:crDate>\n"
                "</contact:creData>\n"
                "</resData>\n"
                "<trID>\n"
                "<clTRID>caae2895-fe01-4f1c-a892-115b17315acc</clTRID>\n"
                "<svTRID>CIRA-000062214171-0000000003</svTRID>\n"
                "</trID>\n"
                "</response>",
                "reason": None,
                "repository_object_id": None,
                "server_transaction_id": "CIRA-000062214171-0000000003",
                "result_data": None,
            }
        )

        create_params = ContactData(
            id="inz-contact-1",
            email="epp@internetnz.net.nz",
            postal_info=PostalInfoData(
                name="IRS EPP",
                organization="INZ",
                address=AddressData(
                    street_1="18 test street",
                    street_2="Wellington CBD",
                    city="Wellington",
                    country_code="NZ",
                    province="Wellington",
                    postal_code="6011",
                ),
            ),
            phone="+64.111111111",
        )

        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        contact.execute = MagicMock(return_value=expected_result)

        result = contact.create(create_params)

        self.assertEqual(result, expected_result)

    def test_delete(self) -> None:
        expected_result = EppResultData(
            **{
                "client_transaction_id": "a21a659d-5040-4848-9f5f-0cffa0ff62d1",
                "code": 1000,
                "message": "Command completed successfully",
                "raw_response": "<response>\n"
                '<result code="1000">\n'
                "<msg>Command completed successfully</msg>\n"
                "</result>\n"
                "<trID>\n"
                "<clTRID>a21a659d-5040-4848-9f5f-0cffa0ff62d1</clTRID>\n"
                "<svTRID>CIRA-000062220522-0000000004</svTRID>\n"
                "</trID>\n"
                "</response>",
                "reason": None,
                "repository_object_id": None,
                "server_transaction_id": "CIRA-000062220522-0000000004",
                "result_data": None,
            }
        )

        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        contact.execute = MagicMock(return_value=expected_result)

        result = contact.delete("inz-contact-1")

        self.assertEqual(result, expected_result)

    def test_update(self) -> None:
        update_params = ContactData(
            id="inz-contact-1",
            email="ehsan@internetnz.net.nz",
            postal_info=PostalInfoData(name="IRS EPP2"),
        )

        expected_result = EppResultData(
            **{
                "client_transaction_id": "0e872842-b77b-4800-9572-c72e46e068de",
                "code": 1000,
                "message": "Command completed successfully",
                "raw_response": "<response>\n"
                '<result code="1000">\n'
                "<msg>Command completed successfully</msg>\n"
                "</result>\n"
                "<trID>\n"
                "<clTRID>0e872842-b77b-4800-9572-c72e46e068de</clTRID>\n"
                "<svTRID>CIRA-000062223355-0000000004</svTRID>\n"
                "</trID>\n"
                "</response>",
                "reason": None,
                "repository_object_id": None,
                "server_transaction_id": "CIRA-000062223355-0000000004",
                "result_data": None,
            }
        )

        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        contact.execute = MagicMock(return_value=expected_result)

        result = contact.update(update_params)

        _, call_kwargs = contact.execute.call_args
        self.assertTrue(call_kwargs["postalinfo_change"])
        self.assertEqual(result, expected_result)

    def test_update_without_postal_info(self) -> None:
        """Regression test: update() must not raise AttributeError when postal_info=None."""
        update_params = ContactData(
            id="inz-contact-1",
            email="ehsan@internetnz.net.nz",
            postal_info=None,
        )

        expected_result = EppResultData(
            **{
                "client_transaction_id": "0e872842-b77b-4800-9572-c72e46e068d2",
                "code": 1000,
                "message": "Command completed successfully",
                "raw_response": "<response>\n"
                '<result code="1000">\n'
                "<msg>Command completed successfully</msg>\n"
                "</result>\n"
                "<trID>\n"
                "<clTRID>0e872842-b77b-4800-9572-c72e46e068d2</clTRID>\n"
                "<svTRID>CIRA-000062223355-0000000004</svTRID>\n"
                "</trID>\n"
                "</response>",
                "reason": None,
                "repository_object_id": None,
                "server_transaction_id": "CIRA-000062223355-0000000004",
                "result_data": None,
            }
        )

        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        contact.execute = MagicMock(return_value=expected_result)

        result = contact.update(update_params)

        _, call_kwargs = contact.execute.call_args
        self.assertFalse(call_kwargs["postalinfo_change"])
        self.assertEqual(result, expected_result)

    def test_create_generates_password_when_not_supplied(self) -> None:
        """contact.create() must auto-generate a password when none is provided."""
        create_params = ContactData(
            id="inz-contact-1",
            email="epp@internetnz.net.nz",
            postal_info=PostalInfoData(
                name="IRS EPP",
                address=AddressData(
                    street_1="18 test street",
                    city="Wellington",
                    country_code="NZ",
                ),
            ),
        )

        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        contact.execute = MagicMock(
            return_value=EppResultData(
                code=1000,
                message="Command completed successfully",
                raw_response="",
                result_data=None,
            )
        )

        contact.create(create_params)

        _, kwargs = contact.execute.call_args
        self.assertIn("password", kwargs)
        self.assertTrue(
            kwargs["password"], "Password should be a non-empty generated string"
        )

    def test_update_does_not_generate_password_when_not_supplied(self) -> None:
        """contact.update() must NOT generate or include a password when none is provided."""
        update_params = ContactData(
            id="inz-contact-1",
            email="epp@internetnz.net.nz",
            postal_info=PostalInfoData(name="IRS EPP2"),
        )

        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        contact.execute = MagicMock(
            return_value=EppResultData(
                code=1000,
                message="Command completed successfully",
                raw_response="",
                result_data=None,
            )
        )

        contact.update(update_params)

        _, kwargs = contact.execute.call_args
        self.assertFalse(
            kwargs.get("password"),
            "Password should not be set when not supplied to update()",
        )

    def test_create_with_explicit_password(self) -> None:
        """contact.create() must use the explicit password when provided, not generate one."""
        create_params = ContactData(
            id="inz-contact-1",
            email="epp@internetnz.net.nz",
            postal_info=PostalInfoData(
                name="IRS EPP",
                address=AddressData(
                    street_1="Willis Street",
                    city="Wellington",
                    country_code="NZ",
                ),
            ),
            password="MyExplicitPassword123",
        )

        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        contact.execute = MagicMock(
            return_value=EppResultData(
                code=1000,
                message="Command completed successfully",
                raw_response="",
                result_data=None,
            )
        )

        contact.create(create_params)

        _, kwargs = contact.execute.call_args
        self.assertEqual(
            kwargs["password"],
            "MyExplicitPassword123",
            "Explicit password should be used",
        )

    def test_info_without_password(self) -> None:
        """contact.info() must handle response when no <contact:pw> node is present."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        execute_result = EppResultData(
            **{
                "client_transaction_id": "5123c3d4-79ce-4d87-ad7b-d234eb992474",
                "code": 1000,
                "message": "Command completed successfully",
                "raw_response": "<response>\n"
                '<result code="1000">\n'
                "<msg>Command completed successfully</msg>\n"
                "</result>\n"
                "<resData>\n"
                "<contact:infData>\n"
                "<contact:id>inz-contact-1</contact:id>\n"
                "<contact:roid>9175701-INZ</contact:roid>\n"
                '<contact:status s="linked"/>\n'
                '<contact:postalInfo type="loc">\n'
                "<contact:name>inz</contact:name>\n"
                "<contact:addr>\n"
                "<contact:street>Test street</contact:street>\n"
                "<contact:city>Wellington</contact:city>\n"
                "<contact:cc>NZ</contact:cc>\n"
                "</contact:addr>\n"
                "</contact:postalInfo>\n"
                "<contact:email>inz@internet.net.nz</contact:email>\n"
                "<contact:clID>933</contact:clID>\n"
                "<contact:crID>933</contact:crID>\n"
                "<contact:crDate>2023-02-23T02:59:16.784Z</contact:crDate>\n"
                "<contact:upID>CIRA_RAR_1</contact:upID>\n"
                "<contact:upDate>2023-02-23T21:59:01.021Z</contact:upDate>\n"
                "</contact:infData>\n"
                "</resData>\n"
                "<trID>\n"
                "<clTRID>5123c3d4-79ce-4d87-ad7b-d234eb992474</clTRID>\n"
                "<svTRID>CIRA-000062211375-0000000003</svTRID>\n"
                "</trID>\n"
                "</response>",
                "reason": None,
                "repository_object_id": "9175701-INZ",
                "server_transaction_id": "CIRA-000062211375-0000000003",
                "result_data": None,
            }
        )

        contact.execute = MagicMock(return_value=execute_result)
        result = contact.info("inz-contact-1")
        # Missing <contact:pw> now yields None (the dataclass default) instead of
        # the old "" sentinel, consistent with all other absent response fields.
        self.assertIsNone(result.result_data.password)

    def test_data_to_dict_with_int_type(self) -> None:
        """_data_to_dict should correctly extract type='int' from postal_info."""
        data = ContactData(
            id="id",
            postal_info=PostalInfoData(
                name="name",
                organization="organization",
                type="int",
                address=AddressData(
                    city="city",
                    country_code="country_code",
                ),
            ),
        )
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        result = contact._data_to_dict(data)
        self.assertEqual(result["type"], "int")

    def test_create_with_int_type(self) -> None:
        """contact.create() must pass type='int' when postal_info type is 'int'."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        contact.execute = MagicMock(
            return_value=EppResultData(
                code=1000,
                message="Command completed successfully",
                raw_response="",
                result_data=None,
            )
        )
        create_params = ContactData(
            id="test-contact",
            email="test@example.com",
            postal_info=PostalInfoData(
                name="International Contact",
                type="int",
                address=AddressData(
                    street_1="123 Int St",
                    city="Tokyo",
                    country_code="JP",
                ),
            ),
        )
        contact.create(create_params)
        _, kwargs = contact.execute.call_args
        self.assertEqual(kwargs["type"], "int")

    def test_create_xml_rendering_loc_and_int(self) -> None:
        """Verify CONTACT_CREATE_XML renders correct postalInfo type attribute."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)

        # Default / loc
        loc_contact = ContactData(
            id="loc-contact",
            email="loc@example.com",
            postal_info=PostalInfoData(
                name="Local Contact",
                address=AddressData(
                    city="Wellington",
                    country_code="NZ",
                ),
            ),
        )
        contact.create(loc_contact)
        loc_xml = epp_communicator.execute.call_args[0][0]
        self.assertIn('<contact:postalInfo type="loc">', loc_xml)

        # int
        int_contact = ContactData(
            id="int-contact",
            email="int@example.com",
            postal_info=PostalInfoData(
                name="International Contact",
                type="int",
                address=AddressData(
                    city="Tokyo",
                    country_code="JP",
                ),
            ),
        )
        contact.create(int_contact)
        int_xml = epp_communicator.execute.call_args[0][0]
        self.assertIn('<contact:postalInfo type="int">', int_xml)
        self.assertNotIn('<contact:street>', loc_xml)
        self.assertNotIn('<contact:street>', int_xml)

    def test_create_xml_with_street_rendered(self) -> None:
        """Verify CONTACT_CREATE_XML renders street_1 when provided."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)

        contact_data = ContactData(
            id="test-street-contact",
            email="test@example.com",
            postal_info=PostalInfoData(
                name="Street Contact",
                address=AddressData(
                    street_1="100 Customhouse Quay",
                    city="Wellington",
                    country_code="NZ",
                ),
            ),
        )
        contact.create(contact_data)
        xml = epp_communicator.execute.call_args[0][0]
        self.assertIn("<contact:street>100 Customhouse Quay</contact:street>", xml)
        self.assertEqual(xml.count("<contact:street>"), 1)

    def test_create_with_empty_first_street_and_populated_second_street_raises_error(
        self,
    ) -> None:
        """Verify contact.create rejects empty street line preceding populated street line."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)

        contact_data = ContactData(
            id="test-street-contact-2",
            email="test@example.com",
            postal_info=PostalInfoData(
                name="Street Contact",
                address=AddressData(
                    street_1="",
                    street_2="Suite 2",
                    city="Wellington",
                    country_code="NZ",
                ),
            ),
        )
        with self.assertRaises(ValueError) as ctx:
            contact.create(contact_data)
        self.assertIn(
            "Cannot specify 'street_2' or 'street_3' when 'street_1' is empty",
            str(ctx.exception),
        )

    def test_create_with_populated_first_street_and_empty_second_before_third_raises_error(
        self,
    ) -> None:
        """Verify contact.create rejects empty street_2 when street_3 is populated."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)

        contact_data = ContactData(
            id="test-street-contact-3",
            email="test@example.com",
            postal_info=PostalInfoData(
                name="Street Contact",
                address=AddressData(
                    street_1="100 Customhouse Quay",
                    street_2="",
                    street_3="Building B",
                    city="Wellington",
                    country_code="NZ",
                ),
            ),
        )
        with self.assertRaises(ValueError) as ctx:
            contact.create(contact_data)
        self.assertIn(
            "Cannot specify 'street_3' when 'street_2' is empty",
            str(ctx.exception),
        )

    def test_create_xml_trailing_empty_streets_omitted(self) -> None:
        """Verify contact.create omits trailing empty street elements rather than emitting empty tags."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)

        contact_data = ContactData(
            id="test-street-trailing-empty",
            email="test@example.com",
            postal_info=PostalInfoData(
                name="Street Contact",
                address=AddressData(
                    street_1="100 Customhouse Quay",
                    street_2="",
                    street_3="",
                    city="Wellington",
                    country_code="NZ",
                ),
            ),
        )
        contact.create(contact_data)
        xml = epp_communicator.execute.call_args[0][0]
        self.assertIn("<contact:street>100 Customhouse Quay</contact:street>", xml)
        self.assertNotIn("<contact:street></contact:street>", xml)
        self.assertEqual(xml.count("<contact:street>"), 1)

    def test_update_xml_rendering_loc_and_int(self) -> None:
        """Verify CONTACT_UPDATE_XML renders correct postalInfo type attribute."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)

        # loc
        loc_contact = ContactData(
            id="loc-contact",
            postal_info=PostalInfoData(
                name="Local Contact",
                type="loc",
                address=AddressData(
                    city="Wellington",
                    country_code="NZ",
                ),
            ),
        )
        contact.update(loc_contact)
        loc_xml = epp_communicator.execute.call_args[0][0]
        self.assertIn('<contact:postalInfo type="loc">', loc_xml)
        self.assertIn('<contact:city>Wellington</contact:city>', loc_xml)
        self.assertIn('<contact:cc>NZ</contact:cc>', loc_xml)

        # int
        int_contact = ContactData(
            id="int-contact",
            postal_info=PostalInfoData(
                name="International Contact",
                type="int",
                address=AddressData(
                    city="Tokyo",
                    country_code="JP",
                ),
            ),
        )
        contact.update(int_contact)
        int_xml = epp_communicator.execute.call_args[0][0]
        self.assertIn('<contact:postalInfo type="int">', int_xml)
        self.assertIn('<contact:name>International Contact</contact:name>', int_xml)
        self.assertIn('<contact:city>Tokyo</contact:city>', int_xml)
        self.assertIn('<contact:cc>JP</contact:cc>', int_xml)

    def test_update_xml_omitted_secondary_streets_not_rendered(self) -> None:
        """Verify update with only street_1 does not render street_2 or street_3 tags."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)

        update_contact = ContactData(
            id="test-contact",
            postal_info=PostalInfoData(
                name="Test Contact",
                address=AddressData(
                    street_1="123 Main St",
                    city="Wellington",
                    country_code="NZ",
                ),
            ),
        )
        contact.update(update_contact)
        xml = epp_communicator.execute.call_args[0][0]
        self.assertIn("<contact:street>123 Main St</contact:street>", xml)
        self.assertEqual(xml.count("<contact:street>"), 1)

    def test_update_xml_empty_secondary_streets_rendered_for_registry_clearing(
        self,
    ) -> None:
        """Verify update with empty strings for street_2/3 renders empty tags to clear values (e.g. CentralNic)."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)

        update_contact = ContactData(
            id="test-contact",
            postal_info=PostalInfoData(
                name="Test Contact",
                address=AddressData(
                    street_1="123 Main St",
                    street_2="",
                    street_3="",
                    city="Wellington",
                    country_code="NZ",
                ),
            ),
        )
        contact.update(update_contact)
        xml = epp_communicator.execute.call_args[0][0]
        self.assertIn("<contact:street>123 Main St</contact:street>", xml)
        self.assertIn("<contact:street></contact:street>", xml)
        self.assertEqual(xml.count("<contact:street>"), 3)

    def test_update_xml_partial_empty_street_rendered(self) -> None:
        """Verify update with street_2 populated and street_3 empty renders both appropriately."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)

        update_contact = ContactData(
            id="test-contact",
            postal_info=PostalInfoData(
                name="Test Contact",
                address=AddressData(
                    street_1="123 Main St",
                    street_2="Suite 400",
                    street_3="",
                    city="Wellington",
                    country_code="NZ",
                ),
            ),
        )
        contact.update(update_contact)
        xml = epp_communicator.execute.call_args[0][0]
        self.assertIn("<contact:street>123 Main St</contact:street>", xml)
        self.assertIn("<contact:street>Suite 400</contact:street>", xml)
        self.assertIn("<contact:street></contact:street>", xml)
        self.assertEqual(xml.count("<contact:street>"), 3)

    def test_update_xml_status_attributes_are_quoted(self) -> None:
        """Verify CONTACT_UPDATE_XML renders quotes around add_status and remove_status attribute values."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)

        update_contact = ContactData(
            id="test-contact",
            postal_info=PostalInfoData(
                name="Test Contact",
                address=AddressData(
                    street_1="123 Main St",
                    city="Wellington",
                    country_code="NZ",
                ),
            ),
        )
        contact.update(
            update_contact,
            add_status="clientHold",
            remove_status="clientDeleteProhibited",
        )
        xml = epp_communicator.execute.call_args[0][0]
        self.assertIn('<contact:status s="clientHold"/>', xml)
        self.assertIn('<contact:status s="clientDeleteProhibited"/>', xml)
        ET.fromstring(xml)

    def test_update_status_only_does_not_render_empty_chg(self) -> None:
        """Verify CONTACT_UPDATE_XML does not emit an empty <contact:chg> element for status-only updates."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)

        # Status only: no <contact:chg>
        update_contact = ContactData(id="test-contact")
        contact.update(update_contact, add_status="clientHold")
        xml = epp_communicator.execute.call_args[0][0]
        self.assertIn('<contact:status s="clientHold"/>', xml)
        self.assertNotIn("<contact:chg>", xml)
        ET.fromstring(xml)

        # With change: <contact:chg> must be present
        update_contact_with_email = ContactData(id="test-contact", email="test@example.com")
        contact.update(update_contact_with_email)
        xml_with_chg = epp_communicator.execute.call_args[0][0]
        self.assertIn("<contact:chg>", xml_with_chg)
        self.assertIn("<contact:email>test@example.com</contact:email>", xml_with_chg)
        ET.fromstring(xml_with_chg)

    def test_create_contact_with_special_characters_in_name_and_password(self) -> None:
        """contact.create() must not double-escape special characters in name and password."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-contact",
            password="Pass<word>&1",
            postal_info=PostalInfoData(
                name="Smith & Jones <LLC>",
                address=AddressData(city="Wellington", country_code="NZ"),
            ),
            email="test@example.com",
        )
        contact.create(data)
        xml = epp_communicator.execute.call_args[0][0]
        self.assertIn("<contact:name>Smith &amp; Jones &lt;LLC&gt;</contact:name>", xml)
        self.assertIn("<contact:pw>Pass&lt;word&gt;&amp;1</contact:pw>", xml)
        self.assertNotIn("&amp;amp;", xml)
        self.assertNotIn("&amp;lt;", xml)
        self.assertNotIn("&amp;gt;", xml)
        ET.fromstring(xml)

    def test_address_data_sparse_streets_raises_value_error(self) -> None:
        """Verify AddressData rejects sparse street updates that skip preceding lines."""
        # Case 1: street_2 provided when street_1 is omitted
        with self.assertRaises(ValueError) as ctx:
            AddressData(
                street_1=None,
                street_2="Suite 2",
                city="Wellington",
                country_code="NZ",
            )
        self.assertIn(
            "Cannot specify 'street_2' or 'street_3' when preceding street lines are omitted",
            str(ctx.exception),
        )

        # Case 2: street_3 provided when street_1 is omitted
        with self.assertRaises(ValueError) as ctx:
            AddressData(
                street_1=None,
                street_3="Building B",
                city="Wellington",
                country_code="NZ",
            )
        self.assertIn(
            "Cannot specify 'street_2' or 'street_3' when preceding street lines are omitted",
            str(ctx.exception),
        )

        # Case 3: street_3 provided when street_2 is omitted (gap in middle)
        with self.assertRaises(ValueError) as ctx:
            AddressData(
                street_1="123 Main St",
                street_2=None,
                street_3="Building B",
                city="Wellington",
                country_code="NZ",
            )
        self.assertIn(
            "Cannot specify 'street_3' when 'street_2' is omitted",
            str(ctx.exception),
        )

        # Case 4: street_3 set to empty string when street_2 is omitted
        with self.assertRaises(ValueError) as ctx:
            AddressData(
                street_1="123 Main St",
                street_2=None,
                street_3="",
                city="Wellington",
                country_code="NZ",
            )
        self.assertIn(
            "Cannot specify 'street_3' when 'street_2' is omitted",
            str(ctx.exception),
        )

    def test_address_data_mutated_after_construction_raises_value_error(
        self,
    ) -> None:
        """Verify mutating AddressData after construction to introduce gaps is caught during serialization."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)

        # Construct a valid 3-line address
        addr = AddressData(
            street_1="123 Main St",
            street_2="Suite 2",
            street_3="Building B",
            city="Wellington",
            country_code="NZ",
        )
        # Mutate to create a gap (street_2=None while street_3 is present)
        addr.street_2 = None

        contact_data = ContactData(
            id="test-mutated-contact",
            email="test@example.com",
            postal_info=PostalInfoData(
                name="Test Contact",
                address=addr,
            ),
        )

        with self.assertRaises(ValueError) as ctx:
            contact.update(contact_data)
        self.assertIn(
            "Cannot specify 'street_3' when 'street_2' is omitted",
            str(ctx.exception),
        )

        with self.assertRaises(ValueError) as ctx:
            contact.create(contact_data)
        self.assertIn(
            "Cannot specify 'street_3' when 'street_2' is omitted",
            str(ctx.exception),
        )

    def test_info_with_int_type(self) -> None:
        """contact.info() must parse type='int' from <contact:postalInfo> node."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        execute_result = EppResultData(
            **{
                "client_transaction_id": "5123c3d4-79ce-4d87-ad7b-d234eb992474",
                "code": 1000,
                "message": "Command completed successfully",
                "raw_response": "<response>\n"
                '<result code="1000">\n'
                "<msg>Command completed successfully</msg>\n"
                "</result>\n"
                "<resData>\n"
                "<contact:infData>\n"
                "<contact:id>inz-contact-int</contact:id>\n"
                "<contact:roid>9175701-INZ</contact:roid>\n"
                '<contact:status s="linked"/>\n'
                '<contact:postalInfo type="int">\n'
                "<contact:name>inz int</contact:name>\n"
                "<contact:addr>\n"
                "<contact:street>Test street</contact:street>\n"
                "<contact:city>Tokyo</contact:city>\n"
                "<contact:cc>JP</contact:cc>\n"
                "</contact:addr>\n"
                "</contact:postalInfo>\n"
                "<contact:email>inz@internet.net.nz</contact:email>\n"
                "<contact:clID>933</contact:clID>\n"
                "<contact:crID>933</contact:crID>\n"
                "<contact:crDate>2023-02-23T02:59:16.784Z</contact:crDate>\n"
                "</contact:infData>\n"
                "</resData>\n"
                "<trID>\n"
                "<clTRID>5123c3d4-79ce-4d87-ad7b-d234eb992474</clTRID>\n"
                "<svTRID>CIRA-000062211375-0000000003</svTRID>\n"
                "</trID>\n"
                "</response>",
                "reason": None,
                "repository_object_id": "9175701-INZ",
                "server_transaction_id": "CIRA-000062211375-0000000003",
                "result_data": None,
            }
        )
        contact.execute = MagicMock(return_value=execute_result)
        result = contact.info("inz-contact-int")
        self.assertEqual(result.result_data.postal_info.type, "int")

    def test_postal_info_type_enum(self) -> None:
        """PostalInfoData must accept PostalInfoTypeEnum values."""
        postal_loc = PostalInfoData(name="Loc Name", type=PostalInfoTypeEnum.LOC)
        self.assertEqual(postal_loc.type, "loc")

        postal_int = PostalInfoData(name="Int Name", type=PostalInfoTypeEnum.INT)
        self.assertEqual(postal_int.type, "int")

    def test_postal_info_invalid_type_raises_value_error(self) -> None:
        """PostalInfoData must raise ValueError when type is neither 'loc' nor 'int'."""
        with self.assertRaises(ValueError):
            PostalInfoData(name="Test", type="invalid")

    def test_postal_info_none_type_defaults_to_loc(self) -> None:
        """PostalInfoData must default to 'loc' when type is None."""
        postal = PostalInfoData(name="Test", type=None)
        self.assertEqual(postal.type, "loc")

    def test_data_to_dict_invalid_type_raises_value_error(self) -> None:
        """_data_to_dict must raise ValueError if type is invalid."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-id",
            postal_info=PostalInfoData(name="Test"),
        )
        # Directly bypass dataclass __post_init__ to test _data_to_dict safeguard
        data.postal_info.type = "unsupported"
        with self.assertRaises(ValueError):
            contact._data_to_dict(data)

    def test_data_to_dict_invalid_privacy_raises_value_error(self) -> None:
        """_data_to_dict must raise ValueError if privacy contains invalid element."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(id="test-id")
        # Directly bypass dataclass __post_init__ to test _data_to_dict safeguard
        data.privacy = ["unsupported_element"]
        with self.assertRaises(ValueError):
            contact._data_to_dict(data)

    def test_create_missing_postal_info_raises_value_error(self) -> None:
        """create() must raise ValueError if postal_info is missing."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(id="test-id", postal_info=None)
        with self.assertRaises(ValueError):
            contact.create(data)

    def test_create_missing_name_raises_value_error(self) -> None:
        """create() must raise ValueError if postal_info name is missing."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-id",
            postal_info=PostalInfoData(
                name="",
                address=AddressData(city="Wellington", country_code="NZ"),
            ),
        )
        with self.assertRaises(ValueError):
            contact.create(data)

    def test_create_missing_address_raises_value_error(self) -> None:
        """create() must raise ValueError if address is missing."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-id",
            postal_info=PostalInfoData(name="Test", address=None),
        )
        with self.assertRaises(ValueError):
            contact.create(data)

    def test_create_missing_city_or_country_code_raises_value_error(self) -> None:
        """create() must raise ValueError if city or country_code is missing."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-id",
            postal_info=PostalInfoData(
                name="Test",
                address=AddressData(city="", country_code="NZ"),
            ),
        )
        with self.assertRaises(ValueError):
            contact.create(data)

        data.postal_info.address.city = "Wellington"
        data.postal_info.address.country_code = ""
        with self.assertRaises(ValueError):
            contact.create(data)

    def test_create_missing_email_raises_value_error(self) -> None:
        """create() must raise ValueError if email is missing or empty."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-id",
            email="",
            postal_info=PostalInfoData(
                name="Test",
                address=AddressData(city="Wellington", country_code="NZ"),
            ),
        )
        with self.assertRaises(ValueError) as ctx:
            contact.create(data)
        self.assertEqual(str(ctx.exception), "Contact creation requires 'email'.")

        data.email = None
        with self.assertRaises(ValueError) as ctx:
            contact.create(data)
        self.assertEqual(str(ctx.exception), "Contact creation requires 'email'.")

        data.email = "   "
        with self.assertRaises(ValueError) as ctx:
            contact.create(data)
        self.assertEqual(str(ctx.exception), "Contact creation requires 'email'.")

    def test_update_int_type_missing_address_raises_value_error(self) -> None:
        """update() must raise ValueError if int postal_info lacks address."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-id",
            postal_info=PostalInfoData(
                name="Int Name",
                type="int",
                address=None,
            ),
        )
        with self.assertRaises(ValueError):
            contact.update(data)

    def test_update_int_type_missing_name_raises_value_error(self) -> None:
        """update() must raise ValueError if int postal_info lacks name."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-id",
            postal_info=PostalInfoData(
                name="",
                type="int",
                address=AddressData(city="Tokyo", country_code="JP"),
            ),
        )
        with self.assertRaises(ValueError):
            contact.update(data)

    def test_update_address_missing_city_or_country_code_raises_value_error(self) -> None:
        """update() must raise ValueError if address is provided without city or country_code."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-id",
            postal_info=PostalInfoData(
                name="Name",
                type="loc",
                address=AddressData(city="", country_code="NZ"),
            ),
        )
        with self.assertRaises(ValueError):
            contact.update(data)

        data.postal_info.address.city = "Wellington"
        data.postal_info.address.country_code = ""
        with self.assertRaises(ValueError):
            contact.update(data)

    def test_update_empty_postal_info_raises_value_error(self) -> None:
        """update() must raise ValueError if postal_info has neither name, org, nor address."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-id",
            postal_info=PostalInfoData(
                name="",
                organization="",
                address=None,
            ),
        )
        with self.assertRaises(ValueError):
            contact.update(data)

    def test_update_zero_modification_raises_value_error(self) -> None:
        """update() must raise ValueError if no change or status modification is provided."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(id="test-id")
        with self.assertRaises(ValueError) as ctx:
            contact.update(data)
        self.assertIn("at least one change", str(ctx.exception).lower())

    def test_contact_data_create_client_id(self) -> None:
        """ContactData create_client_id field."""
        data = ContactData(id="contact-1", create_client_id="client123")
        self.assertEqual(data.create_client_id, "client123")

    def test_contact_data_privacy_field(self) -> None:
        """ContactData accepts privacy list."""
        data = ContactData(id="contact-1", privacy=["voice", "email"])
        self.assertEqual(data.privacy, ["voice", "email"])

    def test_create_contact_with_privacy_renders_disclose(self) -> None:
        """contact.create() with privacy renders <contact:disclose> elements."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-contact",
            email="test@example.com",
            postal_info=PostalInfoData(
                name="Test Name",
                address=AddressData(city="Wellington", country_code="NZ"),
            ),
            privacy=["voice", "email"],
        )
        contact.create(data)
        xml = epp_communicator.execute.call_args[0][0]
        self.assertIn('<contact:disclose flag="0">', xml)
        self.assertIn("<contact:voice/>", xml)
        self.assertIn("<contact:email/>", xml)
        ET.fromstring(xml)

    def test_update_contact_with_privacy_renders_disclose(self) -> None:
        """contact.update() with privacy renders <contact:disclose> elements inside <contact:chg>."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-contact",
            privacy=["voice", "email"],
        )
        contact.update(data)
        xml = epp_communicator.execute.call_args[0][0]
        self.assertIn("<contact:chg>", xml)
        self.assertIn('<contact:disclose flag="0">', xml)
        self.assertIn("<contact:voice/>", xml)
        self.assertIn("<contact:email/>", xml)
        ET.fromstring(xml)

    def test_contact_data_invalid_privacy_raises_value_error(self) -> None:
        """ContactData must raise ValueError if privacy contains invalid disclosure elements."""
        with self.assertRaises(ValueError) as ctx:
            ContactData(id="test-contact", privacy=["voice", "invalid_element"])
        self.assertIn("invalid_element", str(ctx.exception))

    def test_info_parses_disclose_privacy_elements(self) -> None:
        """contact.info() must parse <contact:disclose> child tags into ContactData.privacy."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        execute_result = EppResultData(
            **{
                "client_transaction_id": "5123c3d4-79ce-4d87-ad7b-d234eb992474",
                "code": 1000,
                "message": "Command completed successfully",
                "raw_response": "<response>\n"
                '<result code="1000">\n'
                "<msg>Command completed successfully</msg>\n"
                "</result>\n"
                "<resData>\n"
                "<contact:infData>\n"
                "<contact:id>inz-contact-1</contact:id>\n"
                "<contact:roid>9175701-INZ</contact:roid>\n"
                '<contact:status s="linked"/>\n'
                '<contact:postalInfo type="loc">\n'
                "<contact:name>inz</contact:name>\n"
                "<contact:addr>\n"
                "<contact:street>18 test street</contact:street>\n"
                "<contact:city>Wellington</contact:city>\n"
                "<contact:cc>NZ</contact:cc>\n"
                "</contact:addr>\n"
                "</contact:postalInfo>\n"
                "<contact:email>inz@internet.net.nz</contact:email>\n"
                "<contact:voice>+64.4123456</contact:voice>\n"
                "<contact:clID>933</contact:clID>\n"
                "<contact:crID>933</contact:crID>\n"
                "<contact:crDate>2023-02-23T02:59:16.784Z</contact:crDate>\n"
                '<contact:disclose flag="0">\n'
                "<contact:voice/>\n"
                "<contact:email/>\n"
                "</contact:disclose>\n"
                "</contact:infData>\n"
                "</resData>\n"
                "<trID>\n"
                "<clTRID>5123c3d4-79ce-4d87-ad7b-d234eb992474</clTRID>\n"
                "<svTRID>CIRA-000062211375-0000000003</svTRID>\n"
                "</trID>\n"
                "</response>",
                "reason": None,
                "repository_object_id": "9175701-INZ",
                "server_transaction_id": "CIRA-000062211375-0000000003",
                "result_data": None,
            }
        )
        contact.execute = MagicMock(return_value=execute_result)
        result = contact.info("inz-contact-1")
        self.assertEqual(result.result_data.privacy, ["voice", "email"])

    def test_info_disclose_flag_1_does_not_populate_privacy(self) -> None:
        """contact.info() must NOT assign privacy elements when disclose flag='1' (disclosure allowed)."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        execute_result = EppResultData(
            **{
                "client_transaction_id": "5123c3d4-79ce-4d87-ad7b-d234eb992474",
                "code": 1000,
                "message": "Command completed successfully",
                "raw_response": "<response>\n"
                '<result code="1000">\n'
                "<msg>Command completed successfully</msg>\n"
                "</result>\n"
                "<resData>\n"
                "<contact:infData>\n"
                "<contact:id>inz-contact-1</contact:id>\n"
                "<contact:roid>9175701-INZ</contact:roid>\n"
                '<contact:status s="linked"/>\n'
                '<contact:postalInfo type="loc">\n'
                "<contact:name>inz</contact:name>\n"
                "<contact:addr>\n"
                "<contact:street>18 test street</contact:street>\n"
                "<contact:city>Wellington</contact:city>\n"
                "<contact:cc>NZ</contact:cc>\n"
                "</contact:addr>\n"
                "</contact:postalInfo>\n"
                "<contact:email>inz@internet.net.nz</contact:email>\n"
                "<contact:voice>+64.4123456</contact:voice>\n"
                "<contact:clID>933</contact:clID>\n"
                "<contact:crID>933</contact:crID>\n"
                "<contact:crDate>2023-02-23T02:59:16.784Z</contact:crDate>\n"
                '<contact:disclose flag="1">\n'
                "<contact:voice/>\n"
                "<contact:email/>\n"
                "</contact:disclose>\n"
                "</contact:infData>\n"
                "</resData>\n"
                "<trID>\n"
                "<clTRID>5123c3d4-79ce-4d87-ad7b-d234eb992474</clTRID>\n"
                "<svTRID>CIRA-000062211375-0000000003</svTRID>\n"
                "</trID>\n"
                "</response>",
                "reason": None,
                "repository_object_id": "9175701-INZ",
                "server_transaction_id": "CIRA-000062211375-0000000003",
                "result_data": None,
            }
        )
        contact.execute = MagicMock(return_value=execute_result)
        result = contact.info("inz-contact-1")
        self.assertIsNone(result.result_data.privacy)

    def test_create_contact_with_postal_privacy_renders_type_attribute(self) -> None:
        """contact.create() renders required type='loc' on name, org, addr disclosure tags."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-contact",
            email="test@example.com",
            postal_info=PostalInfoData(
                name="Test Name",
                organization="Test Org",
                address=AddressData(city="Wellington", country_code="NZ"),
                type="loc",
            ),
            privacy=["name", "org", "addr", "voice"],
        )
        contact.create(data)
        xml = epp_communicator.execute.call_args[0][0]
        self.assertIn('<contact:name type="loc"/>', xml)
        self.assertIn('<contact:org type="loc"/>', xml)
        self.assertIn('<contact:addr type="loc"/>', xml)
        self.assertIn("<contact:voice/>", xml)
        ET.fromstring(xml)

    def test_create_contact_with_int_postal_privacy_renders_int_type(self) -> None:
        """contact.create() with type='int' renders required type='int' on postal disclosure tags."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-contact",
            email="test@example.com",
            postal_info=PostalInfoData(
                name="Test Name",
                address=AddressData(city="Wellington", country_code="NZ"),
                type="int",
            ),
            privacy=["name", "addr"],
        )
        contact.create(data)
        xml = epp_communicator.execute.call_args[0][0]
        self.assertIn('<contact:name type="int"/>', xml)
        self.assertIn('<contact:addr type="int"/>', xml)
        ET.fromstring(xml)

    def test_update_contact_privacy_only_renders_type_loc_by_default(self) -> None:
        """Privacy-only contact.update() renders type='loc' on postal disclosure tags without postalInfo."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-contact",
            privacy=["name", "org", "addr", "voice"],
        )
        contact.update(data)
        xml = epp_communicator.execute.call_args[0][0]
        self.assertIn('<contact:name type="loc"/>', xml)
        self.assertIn('<contact:org type="loc"/>', xml)
        self.assertIn('<contact:addr type="loc"/>', xml)
        self.assertIn("<contact:voice/>", xml)
        self.assertNotIn("<contact:postalInfo", xml)
        ET.fromstring(xml)

    def test_update_contact_privacy_only_with_int_postal_type(self) -> None:
        """Privacy-only update with PostalInfoData(type='int') renders type='int' on disclosure tags."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-contact",
            postal_info=PostalInfoData(name=None, type="int"),
            privacy=["name", "addr"],
        )
        contact.update(data)
        xml = epp_communicator.execute.call_args[0][0]
        self.assertIn('<contact:name type="int"/>', xml)
        self.assertIn('<contact:addr type="int"/>', xml)
        self.assertNotIn("<contact:postalInfo", xml)
        ET.fromstring(xml)

    def test_update_contact_disclosure_with_additional_postal_info(self) -> None:
        """An additional-only update infers disclosure types and honors explicit choices."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        additional = PostalInfoData(
            name="International Name",
            type="int",
            address=AddressData(city="Osaka", country_code="JP"),
        )
        namespaces = {"contact": "urn:ietf:params:xml:ns:contact-1.0"}
        for primary, privacy, expected_types in (
            (None, ["name", "addr"], ("int", "int")),
            (None, ["name:loc", "addr"], ("loc", "int")),
            (PostalInfoData(name=None, type="loc"), ["name", "addr"], ("loc", "loc")),
        ):
            with self.subTest(primary=primary, privacy=privacy):
                contact.update(
                    ContactData(
                        id="test-contact",
                        postal_info=primary,
                        additional_postal_info=additional,
                        privacy=privacy,
                    )
                )
                xml = ET.fromstring(epp_communicator.execute.call_args.args[0])
                postal_blocks = xml.findall(".//contact:postalInfo", namespaces)
                self.assertEqual([block.get("type") for block in postal_blocks], ["int"])
                disclosure = xml.find(".//contact:disclose", namespaces)
                self.assertEqual(disclosure.get("flag"), "0")
                self.assertEqual(
                    tuple(field.get("type") for field in disclosure), expected_types
                )

    def test_privacy_explicit_element_types(self) -> None:
        """privacy elements with explicit types (e.g. 'name:int', 'name:loc') render both."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-contact",
            email="test@example.com",
            postal_info=PostalInfoData(
                name="Test Name",
                address=AddressData(city="Wellington", country_code="NZ"),
            ),
            privacy=["name:int", "name:loc", "voice"],
        )
        contact.create(data)
        xml = epp_communicator.execute.call_args[0][0]
        self.assertIn('<contact:name type="int"/>', xml)
        self.assertIn('<contact:name type="loc"/>', xml)
        self.assertIn("<contact:voice/>", xml)
        ET.fromstring(xml)

    def test_privacy_normalized_to_rfc5733_schema_order(self) -> None:
        """privacy elements supplied out of order are rendered in canonical RFC 5733 schema order."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-contact",
            email="test@example.com",
            postal_info=PostalInfoData(
                name="Test Name",
                organization="Test Org",
                address=AddressData(city="Wellington", country_code="NZ"),
            ),
            privacy=["email", "fax", "voice", "addr", "org", "name"],
        )
        contact.create(data)
        xml = epp_communicator.execute.call_args[0][0]
        # Assert schema sequence: name -> org -> addr -> voice -> fax -> email
        idx_name = xml.index("<contact:name type=")
        idx_org = xml.index("<contact:org type=")
        idx_addr = xml.index("<contact:addr type=")
        idx_voice = xml.index("<contact:voice/>")
        idx_fax = xml.index("<contact:fax/>")
        idx_email = xml.index("<contact:email/>")
        self.assertTrue(idx_name < idx_org < idx_addr < idx_voice < idx_fax < idx_email)
        ET.fromstring(xml)

    def test_privacy_duplicate_elements_deduplicated(self) -> None:
        """privacy elements with duplicate occurrences are rendered exactly once."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-contact",
            email="test@example.com",
            postal_info=PostalInfoData(
                name="Test Name",
                address=AddressData(city="Wellington", country_code="NZ"),
            ),
            privacy=["voice", "email", "voice", "email"],
        )
        contact.create(data)
        xml = epp_communicator.execute.call_args[0][0]
        self.assertEqual(xml.count("<contact:voice/>"), 1)
        self.assertEqual(xml.count("<contact:email/>"), 1)
        ET.fromstring(xml)

    def test_update_privacy_normalized_schema_order_and_deduplication(self) -> None:
        """Privacy-only contact.update() normalizes schema order and eliminates duplicate elements."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="test-contact",
            privacy=["email", "voice", "voice"],
        )
        contact.update(data)
        xml = epp_communicator.execute.call_args[0][0]
        self.assertEqual(xml.count("<contact:voice/>"), 1)
        self.assertEqual(xml.count("<contact:email/>"), 1)
        self.assertTrue(xml.index("<contact:voice/>") < xml.index("<contact:email/>"))
        ET.fromstring(xml)

    def test_info_parses_postal_disclose_types_and_round_trip(self) -> None:
        """Verify contact.info preserves postal disclosure types and round-trips to update."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        execute_result = EppResultData(
            **{
                "client_transaction_id": "5123c3d4-79ce-4d87-ad7b-d234eb992474",
                "code": 1000,
                "message": "Command completed successfully",
                "raw_response": "<response>\n"
                '<result code="1000">\n'
                "<msg>Command completed successfully</msg>\n"
                "</result>\n"
                "<resData>\n"
                "<contact:infData>\n"
                "<contact:id>inz-contact-1</contact:id>\n"
                "<contact:roid>9175701-INZ</contact:roid>\n"
                '<contact:status s="linked"/>\n'
                '<contact:postalInfo type="loc">\n'
                "<contact:name>inz</contact:name>\n"
                "<contact:addr>\n"
                "<contact:street>18 test street</contact:street>\n"
                "<contact:city>Wellington</contact:city>\n"
                "<contact:cc>NZ</contact:cc>\n"
                "</contact:addr>\n"
                "</contact:postalInfo>\n"
                "<contact:email>inz@internet.net.nz</contact:email>\n"
                "<contact:clID>933</contact:clID>\n"
                "<contact:crID>933</contact:crID>\n"
                "<contact:crDate>2023-02-23T02:59:16.784Z</contact:crDate>\n"
                '<contact:disclose flag="0">\n'
                '<contact:name type="int"/>\n'
                '<contact:name type="loc"/>\n'
                '<contact:addr type="loc"/>\n'
                "<contact:voice/>\n"
                "</contact:disclose>\n"
                "</contact:infData>\n"
                "</resData>\n"
                "<trID>\n"
                "<clTRID>5123c3d4-79ce-4d87-ad7b-d234eb992474</clTRID>\n"
                "<svTRID>CIRA-000062211375-0000000003</svTRID>\n"
                "</trID>\n"
                "</response>",
                "reason": None,
                "repository_object_id": "9175701-INZ",
                "server_transaction_id": "CIRA-000062211375-0000000003",
                "result_data": None,
            }
        )
        contact.execute = MagicMock(return_value=execute_result)
        result = contact.info("inz-contact-1")

        # 1. Verify privacy parsed with preserved postal types
        self.assertEqual(
            result.result_data.privacy,
            ["name:int", "name:loc", "addr:loc", "voice"],
        )

        # 2. Verify round-trip update preserves both int and loc disclosure tags
        info_contact_data = result.result_data
        update_contact = Contact(epp_communicator)
        update_contact.update(info_contact_data)
        update_xml = epp_communicator.execute.call_args[0][0]
        self.assertIn('<contact:name type="int"/>', update_xml)
        self.assertIn('<contact:name type="loc"/>', update_xml)
        self.assertIn('<contact:addr type="loc"/>', update_xml)
        self.assertIn("<contact:voice/>", update_xml)
        ET.fromstring(update_xml)

    def test_create_with_multiple_postal_info_renders_both_blocks(self) -> None:
        """contact.create() with postal_info and additional_postal_info renders both <contact:postalInfo> blocks."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        data = ContactData(
            id="multi-create-1",
            email="multi@example.com",
            postal_info=PostalInfoData(
                name="Local Name",
                organization="Local Org",
                type="loc",
                address=AddressData(
                    street_1="123 Local St",
                    city="Wellington",
                    province="WN",
                    postal_code="6011",
                    country_code="NZ",
                ),
            ),
            additional_postal_info=PostalInfoData(
                name="International Name",
                organization="Intl Org",
                type="int",
                address=AddressData(
                    street_1="456 Intl Ave",
                    street_2="Suite 10",
                    city="New York",
                    province="NY",
                    postal_code="10001",
                    country_code="US",
                ),
            ),
        )
        contact.create(data)
        xml = epp_communicator.execute.call_args[0][0]
        self.assertEqual(xml.count("<contact:postalInfo "), 2)
        self.assertIn('<contact:postalInfo type="loc">', xml)
        self.assertIn('<contact:postalInfo type="int">', xml)
        self.assertIn("<contact:name>Local Name</contact:name>", xml)
        self.assertIn("<contact:name>International Name</contact:name>", xml)
        self.assertIn("<contact:street>456 Intl Ave</contact:street>", xml)
        self.assertIn("<contact:street>Suite 10</contact:street>", xml)
        ET.fromstring(xml)

    def test_update_with_multiple_postal_info_and_street_clearing(self) -> None:
        """contact.update() supports both postalInfo blocks, additional-only updates, and blank street clearing."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)

        # 1. Both primary (loc) and additional (int) updated together
        both_data = ContactData(
            id="multi-upd-1",
            postal_info=PostalInfoData(
                name="Updated Loc",
                type="loc",
                address=AddressData(city="Wellington", country_code="NZ"),
            ),
            additional_postal_info=PostalInfoData(
                name="Updated Int",
                type="int",
                address=AddressData(
                    street_1="100 Main St",
                    street_2="",
                    city="Tokyo",
                    country_code="JP",
                ),
            ),
        )
        contact.update(both_data)
        xml_both = epp_communicator.execute.call_args[0][0]
        self.assertEqual(xml_both.count("<contact:postalInfo "), 2)
        self.assertIn('<contact:postalInfo type="loc">', xml_both)
        self.assertIn('<contact:postalInfo type="int">', xml_both)
        self.assertIn("<contact:name>Updated Loc</contact:name>", xml_both)
        self.assertIn("<contact:name>Updated Int</contact:name>", xml_both)
        self.assertIn("<contact:street></contact:street>", xml_both)
        ET.fromstring(xml_both)

        # 2. Only additional_postal_info updated (postal_info=None)
        add_only = ContactData(
            id="multi-upd-2",
            postal_info=None,
            additional_postal_info=PostalInfoData(
                name="Only Int",
                type="int",
                address=AddressData(city="Osaka", country_code="JP"),
            ),
        )
        contact.update(add_only)
        xml_add_only = epp_communicator.execute.call_args[0][0]
        self.assertEqual(xml_add_only.count("<contact:postalInfo "), 1)
        self.assertIn('<contact:postalInfo type="int">', xml_add_only)
        self.assertIn("<contact:name>Only Int</contact:name>", xml_add_only)
        ET.fromstring(xml_add_only)

    def test_multiple_postal_info_round_trip_info_to_create_and_update(self) -> None:
        """Contact.info() with loc + int postalInfo round-trips cleanly into create() and update()."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)
        raw_xml = (
            "<response>\n"
            '  <result code="1000"><msg>Command completed successfully</msg></result>\n'
            "  <resData>\n"
            "    <contact:infData>\n"
            "      <contact:id>rt-multi</contact:id>\n"
            '      <contact:status s="ok"/>\n'
            '      <contact:postalInfo type="loc">\n'
            "        <contact:name>Loc Person</contact:name>\n"
            "        <contact:addr>\n"
            "          <contact:street>1 Loc Rd</contact:street>\n"
            "          <contact:city>Wellington</contact:city>\n"
            "          <contact:cc>NZ</contact:cc>\n"
            "        </contact:addr>\n"
            "      </contact:postalInfo>\n"
            '      <contact:postalInfo type="int">\n'
            "        <contact:name>Int Person</contact:name>\n"
            "        <contact:addr>\n"
            "          <contact:street>2 Int Blvd</contact:street>\n"
            "          <contact:city>Sydney</contact:city>\n"
            "          <contact:cc>AU</contact:cc>\n"
            "        </contact:addr>\n"
            "      </contact:postalInfo>\n"
            "      <contact:email>rt@example.nz</contact:email>\n"
            "      <contact:clID>ClientA</contact:clID>\n"
            "    </contact:infData>\n"
            "  </resData>\n"
            "</response>"
        )
        execute_result = EppResultData(
            code=1000,
            message="Command completed successfully",
            raw_response=raw_xml,
            result_data=None,
        )
        contact.execute = MagicMock(return_value=execute_result)
        info_result = contact.info("rt-multi")

        create_contact = Contact(epp_communicator)
        create_contact.create(info_result.result_data)
        create_xml = epp_communicator.execute.call_args[0][0]
        self.assertEqual(create_xml.count("<contact:postalInfo "), 2)
        self.assertIn("<contact:name>Loc Person</contact:name>", create_xml)
        self.assertIn("<contact:name>Int Person</contact:name>", create_xml)
        ET.fromstring(create_xml)

        update_contact = Contact(epp_communicator)
        update_contact.update(info_result.result_data)
        update_xml = epp_communicator.execute.call_args[0][0]
        self.assertEqual(update_xml.count("<contact:postalInfo "), 2)
        self.assertIn("<contact:name>Loc Person</contact:name>", update_xml)
        self.assertIn("<contact:name>Int Person</contact:name>", update_xml)
        ET.fromstring(update_xml)

    def test_multiple_postal_info_validation_errors(self) -> None:
        """Duplicate postal types, missing required fields, and empty additional_postal_info raise ValueError."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)

        # Duplicate type ('loc' + 'loc') in create()
        dup_create = ContactData(
            id="dup-1",
            email="dup@example.com",
            postal_info=PostalInfoData(
                name="First",
                type="loc",
                address=AddressData(city="Wellington", country_code="NZ"),
            ),
            additional_postal_info=PostalInfoData(
                name="Second",
                type="loc",
                address=AddressData(city="Auckland", country_code="NZ"),
            ),
        )
        with self.assertRaises(ValueError):
            contact.create(dup_create)

        # Duplicate type ('int' + 'int') in update()
        dup_update = ContactData(
            id="dup-2",
            postal_info=PostalInfoData(
                name="First",
                type="int",
                address=AddressData(city="Tokyo", country_code="JP"),
            ),
            additional_postal_info=PostalInfoData(
                name="Second",
                type="int",
                address=AddressData(city="Osaka", country_code="JP"),
            ),
        )
        with self.assertRaises(ValueError):
            contact.update(dup_update)

        # Missing required fields in additional_postal_info on create()
        missing_add_create = ContactData(
            id="bad-add-1",
            email="bad@example.com",
            postal_info=PostalInfoData(
                name="Primary",
                type="loc",
                address=AddressData(city="Wellington", country_code="NZ"),
            ),
            additional_postal_info=PostalInfoData(
                name="Secondary",
                type="int",
                address=None,
            ),
        )
        with self.assertRaises(ValueError):
            contact.create(missing_add_create)

        # Empty additional_postal_info in update()
        empty_add_update = ContactData(
            id="bad-add-2",
            additional_postal_info=PostalInfoData(name=None, organization=None, address=None),
        )
        with self.assertRaises(ValueError):
            contact.update(empty_add_update)

    def test_update_type_only_primary_hint_with_same_type_additional(self) -> None:
        """A type-only primary block is a disclosure hint, not a duplicate postal block."""
        epp_communicator = MagicMock(EppCommunicator)
        contact = Contact(epp_communicator)

        data = ContactData(
            id="hint-1",
            postal_info=PostalInfoData(name=None, type="int"),
            additional_postal_info=PostalInfoData(
                name="Jane",
                type="int",
                address=AddressData(city="Wellington", country_code="NZ"),
            ),
            privacy=["name", "addr"],
        )
        contact.update(data)
        xml = epp_communicator.execute.call_args[0][0]

        # Only the additional 'int' block is rendered; the hint is not emitted.
        self.assertEqual(xml.count("<contact:postalInfo"), 1)
        self.assertIn('<contact:postalInfo type="int">', xml)
        self.assertIn("<contact:name>Jane</contact:name>", xml)
        # The hint still drives the disclosure postal type.
        self.assertIn('<contact:name type="int"/>', xml)
        self.assertIn('<contact:addr type="int"/>', xml)

    def test_data_to_dict_duplicate_postal_type_raises_value_error(self) -> None:
        """_data_to_dict rejects two populated postal blocks with the same type."""
        contact = Contact(MagicMock(EppCommunicator))
        data = ContactData(
            id="dup-3",
            postal_info=PostalInfoData(
                name="First",
                type="loc",
                address=AddressData(city="Wellington", country_code="NZ"),
            ),
            additional_postal_info=PostalInfoData(
                name="Second",
                type="loc",
                address=AddressData(city="Auckland", country_code="NZ"),
            ),
        )
        with self.assertRaises(ValueError):
            contact._data_to_dict(data)

    def test_optional_fields_default_to_none(self) -> None:
        """Optional dataclass fields default to None, not the old "" sentinel (API review 2.2)."""
        contact = ContactData(id="c1")
        for field in ("email", "phone", "fax", "password", "create_date",
                      "create_client_id", "sponsoring_client_id",
                      "update_client_id", "update_date"):
            self.assertIsNone(getattr(contact, field), field)
        self.assertIsNone(PostalInfoData(name="N").organization)
        address = AddressData()
        for field in ("street_1", "street_2", "street_3", "city",
                      "country_code", "province", "postal_code"):
            self.assertIsNone(getattr(address, field), field)

    def test_update_none_street_omitted_but_empty_street_rendered(self) -> None:
        """A None street is omitted from the XML; an explicit "" renders an empty element."""
        contact = Contact(MagicMock(EppCommunicator))
        contact.execute = MagicMock()
        contact.update(ContactData(
            id="c1",
            postal_info=PostalInfoData(
                name="N",
                address=AddressData(street_1="s1", street_2="", city="C", country_code="NZ"),
            ),
        ))
        xml = contact._prepare_command(
            contact.execute.call_args.args[0], **contact.execute.call_args.kwargs
        )
        streets = BeautifulSoup(xml, "xml").find_all("street")
        # street_1="s1" and street_2="" are rendered; street_3=None is omitted.
        self.assertEqual([s.text for s in streets], ["s1", ""])
        # The None organization default must not produce an <org> element.
        self.assertIsNone(BeautifulSoup(xml, "xml").find("org"))

    def test_info_missing_id_raises(self) -> None:
        """A response without the mandatory <contact:id> (RFC 5733 §3.1.2) raises ValueError."""
        contact = Contact(MagicMock(EppCommunicator))
        xml = (
            '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0"><response><resData>'
            '<contact:infData xmlns:contact="urn:ietf:params:xml:ns:contact-1.0">'
            '<contact:roid>R-1</contact:roid>'
            '</contact:infData></resData></response></epp>'
        )
        contact.execute = MagicMock(return_value=EppResultData(
            code=1000, message="Command completed successfully", reason=None,
            raw_response=xml, result_data=None, dry_run=False,
            parsed_xml=BeautifulSoup(xml, "xml"),
        ))
        # <contact:id> is mandatory in infData; its absence is a malformed
        # registry response and must not silently produce a None/"" id.
        with self.assertRaisesRegex(EppMalformedResponseException, "<contact:id>") as ctx:
            contact.info("c1")
        # The full result is attached so callers keep raw_response for registry reports,
        # and the exception stays catchable as ValueError for backward compatibility.
        self.assertIs(ctx.exception.result, contact.execute.return_value)
        self.assertIsInstance(ctx.exception, ValueError)

    def test_info_empty_id_raises(self) -> None:
        """An empty or whitespace-only <contact:id> is malformed and raises."""
        contact = Contact(MagicMock(EppCommunicator))
        for id_xml in ("<contact:id/>", "<contact:id>  </contact:id>"):
            xml = (
                '<epp xmlns="urn:ietf:params:xml:ns:epp-1.0"><response><resData>'
                '<contact:infData xmlns:contact="urn:ietf:params:xml:ns:contact-1.0">'
                f'{id_xml}<contact:roid>R-1</contact:roid>'
                '</contact:infData></resData></response></epp>'
            )
            contact.execute = MagicMock(return_value=EppResultData(
                code=1000, message="Command completed successfully", reason=None,
                raw_response=xml, result_data=None, dry_run=False,
                parsed_xml=BeautifulSoup(xml, "xml"),
            ))
            with self.assertRaises(EppMalformedResponseException):
                contact.info("c1")
