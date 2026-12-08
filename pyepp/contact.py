"""
Contact Mapping Module. This module is used to manage contact objects in Registry.
"""

from enum import Enum
from typing import Any, Literal, Optional, Union
from dataclasses import dataclass, asdict

from pyepp import helper
from pyepp.base_command import BaseCommand
from pyepp.command_templates import (
    CONTACT_CHECK_XML,
    CONTACT_INFO_XML,
    CONTACT_CREATE_XML,
    CONTACT_DELETE_XML,
    CONTACT_UPDATE_XML,
)
from pyepp.epp import EppMalformedResponseException, EppResultCode, EppResultData


class PostalInfoTypeEnum(str, Enum):
    """Postal info type enumeration."""

    LOC = "loc"
    INT = "int"


@dataclass
class AddressData:
    """Contact address data class.

    Street fields (`street_1`, `street_2`, `street_3`) default to `None`, meaning they
    are omitted from the update XML payload (standard RFC 5733 replacement behavior).
    Passing an empty string `""` explicitly renders an empty `<contact:street></contact:street>`
    element in `<contact:update>`, which clears secondary street lines in registries that
    require explicit blank tags (such as CentralNic).

    Street lines in EPP are strictly positional. Sparse updates containing gaps
    (e.g., specifying `street_2` or `street_3` when preceding lines are `None`) are rejected
    with a `ValueError` to prevent unintended positional shifting and registry data corruption.
    """

    street_1: Optional[str] = None
    city: Optional[str] = None
    country_code: Optional[str] = None
    street_2: Optional[str] = None
    street_3: Optional[str] = None
    province: Optional[str] = None
    postal_code: Optional[str] = None

    @staticmethod
    def validate_street_continuity(
        street_1: Optional[str],
        street_2: Optional[str],
        street_3: Optional[str],
    ) -> None:
        """Validate street lines do not have gaps."""
        if street_1 is None and (street_2 is not None or street_3 is not None):
            raise ValueError(
                "Cannot specify 'street_2' or 'street_3' when preceding street lines are omitted."
            )
        if street_2 is None and street_3 is not None:
            raise ValueError(
                "Cannot specify 'street_3' when 'street_2' is omitted."
            )

    def __post_init__(self) -> None:
        """Validate street lines do not have gaps."""
        self.validate_street_continuity(
            self.street_1, self.street_2, self.street_3
        )


@dataclass
class PostalInfoData:
    """Contact postal info data class."""

    name: Optional[str]
    organization: Optional[str] = None
    address: Optional[AddressData] = None
    type: Optional[Union[PostalInfoTypeEnum, Literal["loc", "int"]]] = "loc"

    def __post_init__(self) -> None:
        """Validate type conforms to RFC 5733."""
        if self.type is None:
            self.type = "loc"
        elif isinstance(self.type, PostalInfoTypeEnum):
            self.type = self.type.value
        elif self.type not in ("loc", "int"):
            raise ValueError(
                f"Invalid postal info type '{self.type}'. Must be 'loc' or 'int'."
            )


# RFC 5733 §2.9 defines allowed disclosure elements. Under §4 XML schema,
# POSTAL_DISCLOSE_ELEMENTS ('name', 'org', 'addr') are of type contact:intLocType
# and REQUIRE a type="loc" or type="int" attribute, whereas communication elements
# ('voice', 'fax', 'email') have no attributes.
VALID_PRIVACY_ELEMENTS: frozenset[str] = frozenset(
    ["name", "org", "addr", "voice", "fax", "email"]
)
POSTAL_DISCLOSE_ELEMENTS: frozenset[str] = frozenset(
    ["name", "org", "addr"]
)
DISCLOSE_ELEMENT_ORDER: dict[str, int] = {
    "name": 1,
    "org": 2,
    "addr": 3,
    "voice": 4,
    "fax": 5,
    "email": 6,
}


@dataclass
class ContactData:
    """Contact data class. Contains the properties of the contacts associated with the domain name.

    :param id: Contact ID
    :param email: Contact email address
    :param postal_info: Contact postal info data
    :param status: Contact status list
    :param phone: Contact voice telephone number
    :param fax: Contact facsimile number
    :param password: Contact authorization password
    :param create_date: Contact creation date
    :param create_client_id: Client ID that created the contact
    :param sponsoring_client_id: Sponsoring client ID
    :param update_client_id: Client ID that last updated the contact
    :param update_date: Contact last update date
    :param privacy: Contact elements to redact from disclosure (Whois/RDAP) under RFC 5733 §2.9.
        Valid options: 'name', 'org', 'addr', 'voice', 'fax', 'email'.
        Unqualified postal elements use the primary postal type, the additional postal
        type if the primary block is absent, or 'loc' if neither is provided.
    :param additional_postal_info: Optional secondary contact postal info block (RFC 5733 §3.1.2
        permits up to two <contact:postalInfo> elements: one 'loc' and one 'int').
    """

    # pylint: disable=invalid-name,too-many-instance-attributes
    # Optional fields default to None (not "") so that "field not provided" and
    # "explicitly empty string" remain distinguishable. None values are stripped
    # before template rendering, and "" / None are both falsy in Jinja conditions,
    # so rendered XML is unchanged.
    id: str
    email: Optional[str] = None
    postal_info: Optional[PostalInfoData] = None
    status: Optional[list[str]] = None
    phone: Optional[str] = None
    fax: Optional[str] = None
    password: Optional[str] = None
    create_date: Optional[str] = None
    create_client_id: Optional[str] = None
    sponsoring_client_id: Optional[str] = None
    update_client_id: Optional[str] = None
    update_date: Optional[str] = None
    privacy: Optional[list[str]] = None
    additional_postal_info: Optional[PostalInfoData] = None

    def __post_init__(self) -> None:
        """Validate privacy elements conform to RFC 5733."""
        if self.privacy is not None:
            for item in self.privacy:
                if not isinstance(item, str):
                    raise ValueError(
                        f"Invalid privacy disclosure item: {item}. Must be a string."
                    )
                # Parse optional ':loc' or ':int' suffix (e.g. 'name:int', 'name:loc')
                elem, *ptype_parts = item.split(":", 1)
                if elem not in VALID_PRIVACY_ELEMENTS:
                    raise ValueError(
                        f"Invalid privacy disclosure element '{elem}'. "
                        f"Must be one of {sorted(VALID_PRIVACY_ELEMENTS)}."
                    )
                if ptype_parts:
                    ptype = ptype_parts[0]
                    if ptype not in ("loc", "int"):
                        raise ValueError(
                            f"Invalid postal type '{ptype}' for element '{elem}'. "
                            "Must be 'loc' or 'int'."
                        )
                    if elem not in POSTAL_DISCLOSE_ELEMENTS:
                        raise ValueError(
                            f"Element '{elem}' does not support postal type qualification."
                        )


class Contact(BaseCommand):
    """Epp Contact object class. This class is used to create and manage the contacts within the Registry.

    Contacts are individuals or organizations that are associated with domain names. There are different types of
    contacts including:

    * Registrant - The entity that has the authority to use and manage the domain name.
    * Administrative Contact - Either the Registrant or someone authorized to act on behalf of the Registrant.
    * Technical Contact - A technical contact is an individual identified as a contact for technical information-related
      administration of a registered domain name.
    * Billing Contact - Also known as the Finance Contact, this is the individual or organization responsible for
      payment of fees related to the domain name and will monitor period activity, account balances, and account status.
    """

    @staticmethod
    def _format_privacy_disclosure(
        privacy: list[str], intended_postal_type: str
    ) -> list[dict]:
        """Format privacy elements with intended postal type for disclosure template.

        RFC 5733 requires type="loc" or type="int" on <contact:name>, <contact:org>,
        and <contact:addr> disclosure tags. For postal elements that do not explicitly
        specify a type suffix, we assign the contact's intended postal type.
        Communication elements (voice, fax, email)
        remain without attributes (type=None).

        Elements are deduplicated and normalized to canonical RFC 5733 schema order
        (name -> org -> addr -> voice -> fax -> email).
        """
        seen: set[tuple[str, Optional[str]]] = set()
        disclosure_data: list[dict] = []
        for item in privacy:
            if not isinstance(item, str):
                raise ValueError(
                    f"Invalid privacy disclosure item '{item}'. Must be a string."
                )
            elem, *ptype_parts = item.split(":", 1)
            if elem not in VALID_PRIVACY_ELEMENTS:
                raise ValueError(
                    f"Invalid privacy disclosure element '{elem}'. "
                    f"Must be one of {sorted(VALID_PRIVACY_ELEMENTS)}."
                )
            if ptype_parts:
                ptype = ptype_parts[0]
                if ptype not in ("loc", "int"):
                    raise ValueError(
                        f"Invalid postal type '{ptype}' for element '{elem}'. "
                        "Must be 'loc' or 'int'."
                    )
                if elem not in POSTAL_DISCLOSE_ELEMENTS:
                    raise ValueError(
                        f"Element '{elem}' does not support postal type qualification."
                    )
                actual_type = ptype
            elif elem in POSTAL_DISCLOSE_ELEMENTS:
                actual_type = intended_postal_type
            else:
                actual_type = None

            key = (elem, actual_type)
            if key not in seen:
                seen.add(key)
                disclosure_data.append({"name": elem, "type": actual_type})

        # RFC 5733 §4 XML schema requires elements in strict sequence:
        # name -> org -> addr -> voice -> fax -> email
        disclosure_data.sort(
            key=lambda x: (
                DISCLOSE_ELEMENT_ORDER.get(x["name"], 99),
                0 if x.get("type") == "int" else (1 if x.get("type") == "loc" else 2),
            )
        )
        return disclosure_data

    @staticmethod
    def _flatten_postal_info(postal_dict: dict[str, Any]) -> dict[str, Any]:
        """Flatten a PostalInfoData dictionary and validate its address and type.

        :param postal_dict: Dictionary representation of PostalInfoData
        :return: Flattened dictionary with validated street continuity and postal type
        :raises ValueError: If postal type or street continuity is invalid
        """
        flattened = dict(postal_dict)
        address = flattened.pop("address", None)
        if address:
            AddressData.validate_street_continuity(
                address.get("street_1"),
                address.get("street_2"),
                address.get("street_3"),
            )
            flattened.update(address)

        if "type" in flattened:
            type_val = (
                flattened["type"].value
                if isinstance(flattened["type"], Enum)
                else flattened["type"]
            )
            if type_val not in ("loc", "int"):
                raise ValueError(
                    f"Invalid postal info type '{type_val}'. Must be 'loc' or 'int'."
                )
            flattened["type"] = type_val

        return flattened

    def _data_to_dict(self, data: ContactData) -> dict:
        """Convert a contact dataclass to a dictionary.

        :param data: Contact details

        :return: Contact details
        :rtype: dict
        """
        data_dict = asdict(data)
        postal_info = data_dict.pop("postal_info", None)
        # Pop additional_postal_info without reinserting when None to preserve
        # backward-compatible flat dict output for single-postalInfo contacts.
        additional_postal_info = data_dict.pop("additional_postal_info", None)

        flattened_primary = None
        if postal_info:
            flattened_primary = self._flatten_postal_info(postal_info)
            data_dict.update(flattened_primary)

        if additional_postal_info is not None:
            flattened_additional = self._flatten_postal_info(additional_postal_info)
            # RFC 5733 §3.1.2: A contact may contain at most one 'loc' and one 'int'
            # postalInfo block; two blocks with the same type violate the EPP schema.
            # A type-only primary block (no name/org/address) is merely a disclosure-type
            # hint for privacy-only updates and is never rendered by update(), so it must
            # not be counted as a duplicate. create() validates a complete primary block
            # before reaching here, so this gate does not weaken create().
            if (
                flattened_primary is not None
                and self._has_postal_change(data.postal_info)
                and flattened_primary.get("type", "loc")
                == flattened_additional.get("type", "loc")
            ):
                raise ValueError(
                    "Contact cannot have multiple postal_info blocks with the same type."
                )
            data_dict["additional_postal_info"] = flattened_additional

        if data_dict.get("privacy") is not None:
            # A primary type-only hint still controls disclosure when present.
            # With only an additional block, use its type for unqualified fields.
            disclosure_postal = flattened_primary or data_dict.get(
                "additional_postal_info", {}
            )
            data_dict["privacy"] = self._format_privacy_disclosure(
                data_dict["privacy"], disclosure_postal.get("type", "loc")
            )

        return data_dict

    def check(
        self, contact_ids: list[str], client_transaction_id: Optional[str] = None
    ) -> EppResultData:
        """A successful Contact Check request determines whether a Contact ID is available for use and whether a contact
        can be created in the Registry. When creating a new contact, the Registrar must generate a Registry-unique
        contact ID. A Registry Contact Check request can determine whether an ID is already in use.

        :param contact_ids: List of contact ids
        :param client_transaction_id: Client transaction id

        :return: contact check result
        :rtype: EppResultData
        """
        result = self.execute(
            CONTACT_CHECK_XML,
            ids=contact_ids,
            client_transaction_id=client_transaction_id,
        )

        # In dry-run mode or on error, skip XML payload parsing since there is no response payload
        if int(result.code) != int(EppResultCode.SUCCESS.value) or result.dry_run:
            return result

        raw_response = result.parsed_xml
        # Scope XML parsing to <resData> / <contact:chkData> per RFC 5733 §3.1.1
        # to prevent <cd> elements in <extension> blocks from colliding or crashing.
        res_data = raw_response.find("resData")
        chk_el = (
            (res_data.find("chkData") or res_data)
            if res_data
            else (raw_response.find("chkData") or raw_response)
        )
        contacts_check_data = chk_el.find_all("cd")

        result_data = {}
        for contact_cd in contacts_check_data:
            contact = contact_cd.find("id")
            if not contact:
                continue
            available = contact.get("avail") in ("true", "1")
            # RFC 5733 §3.1.1: <contact:reason> is OPTIONAL even when avail="0"/"false".
            # Safely check that the <reason> node exists before accessing .text to
            # prevent AttributeError crashes on registries that omit reason.
            reason_el = contact_cd.find("reason")
            reason = (
                reason_el.text
                if (not available and reason_el is not None)
                else None
            )
            result_data[contact.text] = {
                "avail": available,
                "reason": reason,
            }

        result.result_data = result_data

        return result

    @staticmethod
    def _parse_postal_info(postal_info_el: Any) -> PostalInfoData:
        """Parse a single <contact:postalInfo> XML element into a PostalInfoData object.

        Queries child elements strictly within the given <postalInfo> element so
        localized and internationalized blocks never merge street or city tags.
        """
        name_el = postal_info_el.find("name", recursive=False)
        org_el = postal_info_el.find("org", recursive=False)
        addr_el = postal_info_el.find("addr", recursive=False)

        address_data = None
        if addr_el:
            streets = addr_el.find_all("street")
            city_el = addr_el.find("city")
            sp_el = addr_el.find("sp")
            pc_el = addr_el.find("pc")
            cc_el = addr_el.find("cc")
            address_data = AddressData(
                street_1=streets[0].text if len(streets) >= 1 else None,
                street_2=streets[1].text if len(streets) >= 2 else None,
                street_3=streets[2].text if len(streets) >= 3 else None,
                city=city_el.text if city_el else None,
                province=sp_el.text if sp_el else None,
                postal_code=pc_el.text if pc_el else None,
                country_code=cc_el.text if cc_el else None,
            )

        return PostalInfoData(
            name=name_el.text if name_el else None,
            organization=org_el.text if org_el else None,
            type=postal_info_el.get("type") or "loc",
            address=address_data,
        )

    # pylint: disable=too-many-locals
    def info(
        self, contact_id: str, client_transaction_id: Optional[str] = None
    ) -> EppResultData:
        """
        A successful Contact Info request retrieves information associated with an existing contact.
        All available information is returned if the querying Registrar is the contact’s sponsor. For a non-sponsoring
        Registrar, all contact information is returned if the correct authorization code is entered. As well, if the
        Authorization Code Expiry has been configured, the authorization code must not be expired. Otherwise,
        the <contact:info> will fail.

        :param contact_id: Contact ID
        :param client_transaction_id: Client transaction id

        :return: Contact details
        :rtype: EppResultData
        :raises EppMalformedResponseException: If a successful response lacks the mandatory <contact:id> element
        """
        result = self.execute(
            CONTACT_INFO_XML, id=contact_id, client_transaction_id=client_transaction_id
        )

        # In dry-run mode or on error, skip XML payload parsing since there is no response payload
        if int(result.code) != int(EppResultCode.SUCCESS.value) or result.dry_run:
            return result

        raw_response = result.parsed_xml

        # Scope XML parsing to <resData> / <contact:infData> per RFC 5730 / RFC 5733
        # to avoid data corruption from colliding tags (e.g. status, crDate, email)
        # in other EPP sections or registry extensions.
        res_data = raw_response.find("resData")
        info_el = (
            (res_data.find("infData") or res_data)
            if res_data
            else (raw_response.find("infData") or raw_response)
        )

        id_el = info_el.find("id", recursive=False)
        cr_date_el = info_el.find("crDate", recursive=False)
        cr_id_el = info_el.find("crID", recursive=False)
        cl_id_el = info_el.find("clID", recursive=False)
        up_id_el = info_el.find("upID", recursive=False)
        up_date_el = info_el.find("upDate", recursive=False)
        # Query communication elements with recursive=False so empty <contact:voice/>,
        # <contact:fax/>, and <contact:email/> tags nested inside <contact:disclose>
        # are not mistaken for contact values when those fields are omitted or redacted.
        voice_el = info_el.find("voice", recursive=False)
        fax_el = info_el.find("fax", recursive=False)
        email_el = info_el.find("email", recursive=False)

        # RFC 5733 §3.1.2 allows up to two <contact:postalInfo> blocks (e.g. 'loc' and 'int').
        # Parse all direct child blocks in document order; fall back to .find() when
        # find_all() returns empty so mocked parsed_xml objects defining only .find() work.
        postal_info_els = info_el.find_all("postalInfo", recursive=False)
        if not postal_info_els:
            first_postal = info_el.find("postalInfo", recursive=False)
            if first_postal is not None:
                postal_info_els = [first_postal]

        postal_info_data = (
            self._parse_postal_info(postal_info_els[0])
            if len(postal_info_els) >= 1
            else None
        )
        additional_postal_info_data = (
            self._parse_postal_info(postal_info_els[1])
            if len(postal_info_els) >= 2
            else None
        )

        # RFC 5733 §3.1.2: <contact:id> is mandatory in infData. A response missing it,
        # or carrying an empty/whitespace-only value, is a malformed registry response,
        # so raise instead of returning a None/"" value that would violate the required
        # `id: str` contract. EppMalformedResponseException carries the result so the
        # caller keeps raw_response / server_transaction_id for reporting to the registry.
        if id_el is None or not (id_el.text or "").strip():
            raise EppMalformedResponseException(
                "Registry response is missing the mandatory <contact:id> element",
                result=result,
            )

        result_data = {
            "id": id_el.text,
            # RFC 5733 §3.1.2 / §2.2: Contact status identifiers are stored in the 's' attribute
            # (e.g. <contact:status s="linked"/>). Fall back to element text if 's' is missing.
            "status": [
                status.get("s") or status.text
                for status in info_el.find_all("status")
            ],
            "create_date": cr_date_el.text if cr_date_el else None,
            "create_client_id": cr_id_el.text if cr_id_el else None,
            "sponsoring_client_id": cl_id_el.text if cl_id_el else None,
            "update_client_id": up_id_el.text if up_id_el else None,
            "update_date": up_date_el.text if up_date_el else None,
            "postal_info": postal_info_data,
            "additional_postal_info": additional_postal_info_data,
            "phone": voice_el.text if voice_el else None,
            "fax": fax_el.text if fax_el else None,
            "email": email_el.text if email_el else None,
        }

        pw_el = info_el.find("pw")
        if pw_el:
            result_data["password"] = pw_el.text

        disclose_el = info_el.find("disclose")
        if disclose_el:
            # RFC 5733 §2.9: flag="0" indicates non-disclosure / redaction (privacy),
            # while flag="1" indicates disclosure is allowed. Only populate privacy
            # when flag is "0" or "false" to prevent marking disclosed fields as private.
            flag = disclose_el.get("flag", "0")
            if flag in ("0", "false"):
                # Preserve postal disclosure types (e.g. 'name:int', 'name:loc') so that
                # both localized and international disclosure settings round-trip losslessly
                # into subsequent update requests instead of collapsing into a single bare tag.
                privacy_items = []
                for el in disclose_el.find_all(recursive=False):
                    if el.name in VALID_PRIVACY_ELEMENTS:
                        ptype = el.get("type")
                        if (
                            el.name in POSTAL_DISCLOSE_ELEMENTS
                            and ptype in ("loc", "int")
                        ):
                            privacy_items.append(f"{el.name}:{ptype}")
                        else:
                            privacy_items.append(el.name)
                result_data["privacy"] = list(dict.fromkeys(privacy_items))

        result.result_data = ContactData(**result_data)

        return result

    @staticmethod
    def _validate_create_postal_info(postal: Optional[PostalInfoData]) -> None:
        """Validate required fields and street continuity on a PostalInfoData for contact creation."""
        if not postal or not postal.name:
            raise ValueError("Contact creation requires postal info with 'name'.")
        if (
            not postal.address
            or not postal.address.city
            or not postal.address.country_code
        ):
            raise ValueError(
                "Contact creation requires postal info address with 'city' and 'country_code'."
            )

        addr = postal.address
        if addr.street_1 == "" and (addr.street_2 or addr.street_3):
            raise ValueError(
                "Cannot specify 'street_2' or 'street_3' when 'street_1' is empty."
            )
        if addr.street_2 == "" and addr.street_3:
            raise ValueError(
                "Cannot specify 'street_3' when 'street_2' is empty."
            )

    def create(
        self, contact: ContactData, client_transaction_id: Optional[str] = None
    ) -> EppResultData:
        """A successful Contact Create request creates a contact object in the Registry. To create a domain name
        successfully, a Registrar does not need to be the sponsor of the related hosts but must be the sponsor of all
        assigned contacts.

        :param contact: Contact
        :param client_transaction_id: Client transaction id

        :return: Result object
        :rtype: EppResultData
        """
        self._validate_create_postal_info(contact.postal_info)
        if contact.additional_postal_info is not None:
            self._validate_create_postal_info(contact.additional_postal_info)
            if (contact.postal_info.type or "loc") == (
                contact.additional_postal_info.type or "loc"
            ):
                raise ValueError(
                    "Contact cannot have multiple postal_info blocks with the same type."
                )

        if not contact.email or not contact.email.strip():
            raise ValueError("Contact creation requires 'email'.")

        params = self._data_to_dict(contact)
        params["client_transaction_id"] = client_transaction_id

        if not params.get("password"):
            params["password"] = helper.generate_password(16)

        result = self.execute(CONTACT_CREATE_XML, **params)

        return result

    def delete(
        self, contact_id: str, client_transaction_id: Optional[str] = None
    ) -> EppResultData:
        """A successful Contact Delete request deletes a contact object from the Registry

        :param contact_id: Contact ID
        :param client_transaction_id: Client transaction id

        :return: Result object
        """
        result = self.execute(
            CONTACT_DELETE_XML,
            id=contact_id,
            client_transaction_id=client_transaction_id,
        )

        return result

    @staticmethod
    def _has_postal_change(postal: Optional[PostalInfoData]) -> bool:
        """Return True when a PostalInfoData instance specifies actual postal changes."""
        return bool(
            postal and (postal.name or postal.organization or postal.address)
        )

    @staticmethod
    def _validate_update_postal_info(postal: PostalInfoData) -> None:
        """Validate a PostalInfoData block for contact update per RFC 5733 §3.2.5."""
        if postal.type == "int":
            if (
                not postal.name
                or not postal.address
                or not postal.address.city
                or not postal.address.country_code
            ):
                raise ValueError(
                    "Postal info update with type 'int' requires complete 'name', 'city', and 'country_code'."
                )
        elif postal.address:
            if not postal.address.city or not postal.address.country_code:
                raise ValueError(
                    "Postal info address update requires both 'city' and 'country_code'."
                )
        elif not postal.name and not postal.organization:
            raise ValueError("Postal info update cannot be empty.")

    def update(
        self,
        contact: ContactData,
        add_status: Optional[str] = None,
        remove_status: Optional[str] = None,
        client_transaction_id: Optional[str] = None,
    ) -> EppResultData:
        """A successful Contact Update request modifies a contact object in the Registry. Updates to Registrant contacts
        must be valid and must be complete.

        :param contact: Contact details to be updated
        :param add_status: Status to be added
        :param remove_status: Status to be removed
        :param client_transaction_id: Client transaction id

        :return: Result object
        :rtype: EppResultData
        """
        # Check if actual postal information (name, org, address) is being modified.
        # If postal_info only specifies type (e.g. type="int" to convey disclosure postal type
        # for a privacy-only update), do not trigger postalinfo_change or validation errors.
        has_postal_change = self._has_postal_change(contact.postal_info)
        has_additional_postal_change = self._has_postal_change(
            contact.additional_postal_info
        )
        if (
            contact.additional_postal_info is not None
            and not has_additional_postal_change
        ):
            raise ValueError("Postal info update cannot be empty.")

        has_chg = bool(
            has_postal_change
            or has_additional_postal_change
            or contact.phone
            or contact.fax
            or contact.email
            or contact.password
            or contact.privacy
        )
        if not (add_status or remove_status or has_chg):
            raise ValueError(
                "Contact update requires at least one change "
                "(postal_info, phone, fax, email, password) or status modification."
            )

        if contact.postal_info and has_postal_change:
            self._validate_update_postal_info(contact.postal_info)
        if contact.additional_postal_info and has_additional_postal_change:
            self._validate_update_postal_info(contact.additional_postal_info)
            if (
                has_postal_change
                and (contact.postal_info.type or "loc")
                == (contact.additional_postal_info.type or "loc")
            ):
                raise ValueError(
                    "Contact cannot have multiple postal_info blocks with the same type."
                )

        params = self._data_to_dict(contact)

        params["add_status"] = add_status
        params["remove_status"] = remove_status

        params["postalinfo_change"] = has_postal_change
        params["additional_postalinfo_change"] = has_additional_postal_change
        if has_additional_postal_change and "additional_postal_info" in params:
            params["additional_postal_info"]["address_change"] = bool(
                contact.additional_postal_info
                and contact.additional_postal_info.address
            )
        else:
            params.pop("additional_postal_info", None)
        params["address_change"] = bool(
            contact.postal_info and contact.postal_info.address
        )
        params["postal_type"] = (
            contact.postal_info.type
            if contact.postal_info and contact.postal_info.type
            else "loc"
        )
        params["client_transaction_id"] = client_transaction_id

        result = self.execute(CONTACT_UPDATE_XML, **params)

        return result
