# pylint: disable=cyclic-import
"""
Contact cli module
"""

import click

from pyepp.cli import utils
from pyepp import Contact, ContactData, PostalInfoData, AddressData


@click.group(name="contact")
@click.pass_context
def contact_group(ctx):
    """
    To work with Contact objects in the registry.
    :param ctx:
    :return:
    """
    ctx.obj.registry_object = Contact(ctx.obj.command_transport)


@click.command(name="info")
@click.argument("contact-id")
@click.option("--client-transaction-id")
@click.pass_context
def contact_info(ctx, contact_id, client_transaction_id) -> None:
    """Returns contact details."""
    result = ctx.obj.info(contact_id, client_transaction_id)
    utils.echo(result)


@click.command(name="check")
@click.argument("contact-ids", nargs=-1, required=True)
@click.option("--client-transaction-id")
@click.pass_context
def contact_check(ctx, contact_ids: tuple, client_transaction_id) -> None:
    """Checks if contact(s) exist in the registry."""
    result = ctx.obj.check(list(contact_ids), client_transaction_id)
    utils.echo(result)


@click.command(name="delete")
@click.argument("contact-id")
@click.option("--client-transaction-id")
@click.pass_context
def contact_delete(ctx, contact_id, client_transaction_id) -> None:
    """Deletes a given contact from registry."""
    result = ctx.obj.delete(contact_id, client_transaction_id)
    utils.echo(result)


@click.command(name="update")
@click.argument("contact-id")
@click.option("--email")
@click.option("--name")
@click.option("--organization")
@click.option("--street-1")
@click.option("--street-2")
@click.option("--street-3")
@click.option("--city", help="required if postal info gets updated.")
@click.option("--province")
@click.option("--postal-code")
@click.option("--country-code", help="required if postal info gets updated.")
@click.option("--phone")
@click.option("--fax")
@click.option("--password")
@click.option("--add-status")
@click.option("--remove-status")
@click.option(
    "--privacy",
    multiple=True,
    type=click.Choice(
        ["name", "org", "addr", "voice", "fax", "email"],
        case_sensitive=False,
    ),
    help="Contact elements to redact from disclosure (Whois/RDAP). "
    "Can be repeated for multiple elements: name, org, addr, voice, fax, email.",
)
@click.option(
    "--type",
    "postal_type",
    type=click.Choice(["loc", "int"], case_sensitive=False),
    help="Postal info type (loc: localized, int: international)",
)
@click.option("--client-transaction-id")
@click.pass_context
# pylint: disable=too-many-arguments, too-many-locals, too-many-boolean-expressions, too-many-positional-arguments
def contact_update(
    ctx,
    contact_id,
    postal_type,
    name,
    organization,
    street_1,
    street_2,
    street_3,
    city,
    province,
    postal_code,
    country_code,
    phone,
    fax,
    email,
    password,
    add_status,
    remove_status,
    privacy,
    client_transaction_id,
) -> None:
    """Updates contact's details.

    CONTACT_ID: Contact id
    """
    has_address_fields = any(
        x is not None
        for x in [
            street_1,
            street_2,
            street_3,
            city,
            province,
            postal_code,
            country_code,
        ]
    )
    has_name_or_org = any([name, organization])
    has_postal_fields = any([has_name_or_org, has_address_fields])
    # Distinguish full postal update from a privacy-only update carrying --type (e.g. --privacy name --type int)
    has_postal_update = has_postal_fields or (postal_type and not privacy)

    postal_info = None
    if has_postal_update:
        if postal_type == "int":
            if not (name and city and country_code):
                raise click.UsageError(
                    "Updating postal info with type 'int' requires --name, --city, and --country-code."
                )
        elif has_address_fields and not (city and country_code):
            raise click.UsageError(
                "Updating contact address requires --city and --country-code."
            )

        address = None
        if has_address_fields or postal_type == "int":
            if street_1 is None and (street_2 is not None or street_3 is not None):
                raise click.UsageError(
                    "Cannot specify --street-2 or --street-3 when preceding street lines are omitted."
                )
            if street_2 is None and street_3 is not None:
                raise click.UsageError(
                    "Cannot specify --street-3 when --street-2 is omitted."
                )
            address = AddressData(
                street_1=street_1,
                street_2=street_2,
                street_3=street_3,
                city=city,
                province=province,
                postal_code=postal_code,
                country_code=country_code,
            )

        postal_info = PostalInfoData(
            name=name,
            organization=organization,
            type=postal_type or "loc",
            address=address,
        )
    elif postal_type and privacy:
        # Carry intended postal type for disclosure tags without creating an address update payload
        postal_info = PostalInfoData(
            name=None,
            organization=None,
            type=postal_type,
            address=None,
        )

    contact_to_update = ContactData(
        id=contact_id,
        email=email,
        phone=phone,
        fax=fax,
        password=password,
        postal_info=postal_info,
        privacy=list(privacy) if privacy else None,
    )

    result = ctx.obj.update(
        contact_to_update, add_status, remove_status, client_transaction_id
    )
    utils.echo(result)


@click.command(name="create")
@click.argument("contact-id")
@click.option("--email", required=True)
@click.option("--name", required=True)
@click.option("--city", required=True)
@click.option("--country-code", required=True)
@click.option(
    "--type",
    "postal_type",
    type=click.Choice(["loc", "int"], case_sensitive=False),
    default="loc",
    show_default=True,
    help="Postal info type (loc: localized, int: international)",
)
@click.option("--organization")
@click.option("--street-1")
@click.option("--street-2")
@click.option("--street-3")
@click.option("--province")
@click.option("--postal-code")
@click.option("--phone")
@click.option("--fax")
@click.option("--password")
@click.option(
    "--privacy",
    multiple=True,
    type=click.Choice(
        ["name", "org", "addr", "voice", "fax", "email"],
        case_sensitive=False,
    ),
    help="Contact elements to redact from disclosure (Whois/RDAP). "
    "Can be repeated for multiple elements: name, org, addr, voice, fax, email.",
)
@click.option("--client-transaction-id")
@click.pass_context
# pylint: disable=too-many-arguments, too-many-locals, too-many-positional-arguments
def contact_create(
    ctx,
    contact_id,
    postal_type,
    name,
    organization,
    street_1,
    street_2,
    street_3,
    city,
    province,
    postal_code,
    country_code,
    phone,
    fax,
    email,
    password,
    privacy,
    client_transaction_id,
) -> None:
    """Creates a new contact in the registry.

    CONTACT_ID: A unique contact id
    """
    if street_1 is None and (street_2 is not None or street_3 is not None):
        raise click.UsageError(
            "Cannot specify --street-2 or --street-3 when preceding street lines are omitted."
        )
    if street_2 is None and street_3 is not None:
        raise click.UsageError(
            "Cannot specify --street-3 when --street-2 is omitted."
        )
    if street_1 == "" and (street_2 or street_3):
        raise click.UsageError(
            "Cannot specify --street-2 or --street-3 when --street-1 is empty."
        )
    if street_2 == "" and street_3:
        raise click.UsageError(
            "Cannot specify --street-3 when --street-2 is empty."
        )

    contact_to_create = ContactData(
        id=contact_id,
        email=email,
        phone=phone,
        fax=fax,
        password=password,
        privacy=list(privacy) if privacy else None,
        postal_info=PostalInfoData(
            name=name,
            organization=organization,
            type=postal_type,
            address=AddressData(
                street_1=street_1,
                street_2=street_2,
                street_3=street_3,
                city=city,
                province=province,
                postal_code=postal_code,
                country_code=country_code,
            ),
        ),
    )

    result = ctx.obj.create(contact_to_create, client_transaction_id)
    utils.echo(result)


contact_group.add_command(contact_check)
contact_group.add_command(contact_info)
contact_group.add_command(contact_delete)
contact_group.add_command(contact_update)
contact_group.add_command(contact_create)
