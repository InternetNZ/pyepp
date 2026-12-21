PyEPP
=====

This is a Python API on `EPP <https://en.wikipedia.org/wiki/Extensible_Provisioning_Protocol>`_
protocol to connect to any registry systems that support EPP and manage the registry objects.
Also, it is a CLI client to interact with the registry systems.
It supports the below RFCs:

* `RFC 5730 - Extensible Provisioning Protocol <https://datatracker.ietf.org/doc/html/rfc5730>`_
* `RFC 5731 - Domain Name Mapping <https://datatracker.ietf.org/doc/html/rfc5731>`_
* `RFC 5732 - Host Mapping <https://datatracker.ietf.org/doc/html/rfc5732>`_
* `RFC 5733 - Contact Mapping <https://datatracker.ietf.org/doc/html/rfc5733>`_
* `RFC 5734 - Transport over TCP <https://datatracker.ietf.org/doc/html/rfc5734>`_


Installation
------------

.. code:: sh

   pip install pyepp

Usage example
-------------

.. code:: python

   from datetime import date

   from pyepp import EppCommunicator
   from pyepp.domain import DomainData, DSRecordData, DNSSECAlgorithm, DigestTypeEnum
   from pyepp.contact import ContactData, PostalInfoData, AddressData
   from pyepp.host import HostData, IPAddressData

   config = {
       "server": "epp.test.net.nz",
       "port": "700",
       "client_cert": "/PATH/TO/YOUR/CLIENT_CERTIFICATE.crt",
       "client_key": "/PATH/TO/YOUR/CLIENT_KEY.pem"
   }

   # Using the Pythonic context manager (recommended):
   # Sub-clients (domain, contact, host, poll) are exposed directly on the communicator instance:
   with EppCommunicator(**config, user="user_name", password="password") as epp:
       hello = epp.hello()
       domain_check = epp.domain.check(['example.nz'])
       contact_info = epp.contact.info('contact-1')
       host_check = epp.host.check(['ns1.example.nz'])
       poll_req = epp.poll.request()

   # Or using Configuration Profiles (AWS CLI style, loaded from ~/.pyepp/config.ini):
   with EppCommunicator.from_profile("ote") as epp:
       domain_check = epp.domain.check(['example.nz'])
       contact_check = epp.contact.check(['contact-1', 'contact-2'])
       host_check = epp.host.check(['ns1.example.nz'])
       poll_req = epp.poll.request()

   # Or using manual sequence management:
   epp = EppCommunicator(**config)

   connect = epp.connect()
   login = epp.login("user_name", "password")
   # Sends a hello request and receive greeting in respond
   hello = epp.hello()

   # Sub-clients are accessible directly on the communicator (recommended)
   # Note: direct instantiation (e.g. Contact(epp), Domain(epp)) remains fully supported for backward compatibility.
   contact_check = epp.contact.check(['contact-1', 'contact-2'])

   # Create a new contact
   contact_create_params = ContactData(
       id='contact-1',
       email='epp@example.net.nz',
       postal_info=PostalInfoData(
           name='Registrar 1',
           organization='Registrar 1',
           address=AddressData(
               street_1='18 Registrar Street',
               street_2='Registrar CBD',
               city='Registrar',
               country_code='NZ',
               province='Registrar',
               postal_code='6011'
           ),
       ),
       phone='+64.111111111'
   )
   contact_create = epp.contact.create(contact_create_params)

   # Get contact details
   contact_info = epp.contact.info('contact-1')

   # Update contact details (standard update: omitted streets are not sent)
   contact_update_params = ContactData(
       id='contact-1',
       postal_info=PostalInfoData(
           name='Registrar 1',
           address=AddressData(
               street_1='20 Updated Street',
               city='Auckland',
               country_code='NZ',
           ),
       ),
   )
   contact_update = epp.contact.update(contact_update_params)

   # To explicitly clear secondary street lines in registries requiring empty tags (e.g., CentralNic):
   contact_clear_streets = ContactData(
       id='contact-1',
       postal_info=PostalInfoData(
           name='Registrar 1',
           address=AddressData(
               street_1='20 Updated Street',
               street_2='',  # renders <contact:street></contact:street> to clear Line 2
               street_3='',  # renders <contact:street></contact:street> to clear Line 3
               city='Auckland',
               country_code='NZ',
           ),
       ),
   )
   epp.contact.update(contact_clear_streets)

.. note::
   Street lines in EPP (RFC 5733) are strictly positional and sequential (Line 1, Line 2, Line 3).
   PyEPP rejects sparse street updates containing gaps (raising ``ValueError``):

   * If you provide ``street_2``, ``street_1`` must also be provided.
   * If you provide ``street_3``, ``street_2`` (and ``street_1``) must also be provided.

   To update or clear a later line, always resend the preceding lines to preserve positional integrity.

.. note::
   Optional fields in ``ContactData``, ``DomainData``, ``HostData``, ``PostalInfoData``
   and ``AddressData`` default to ``None`` (not empty strings), so "field not provided"
   is distinguishable from an explicitly empty string. ``None`` fields are omitted from
   the rendered command, and most optional fields also omit explicitly-empty strings.
   The notable exception is street lines in ``Contact.update()``: there, an explicit
   empty string (e.g. ``street_2=''``) renders an empty ``<contact:street>`` element
   to clear a street line (street continuity rules still apply). ``Contact.create()``
   omits empty streets as well, since there is nothing to clear. Fields returned by
   ``info()`` for data absent from the registry response are also ``None``.

.. code:: python

   # Check domains availability
   domain_check = epp.domain.check(['domain1.nz', 'domain2.nz'])

   # Create a new domain name
   domain_create_params = DomainData(
       domain_name='example.nz',
       registrant='contact-1',
       admin='contact-1',
       tech='contact-1',
       billing='contact-3',
       period=3,
       host=['01y.test-indwrx2vkicn2otgm3otav5wpnzvjd.co.nz', '0d9x6239.example.co.nz'],
       dns_sec=[DSRecordData(
           key_tag=1235,
           algorithm=DNSSECAlgorithm.DSA_SHA_1,
           digest_type=DigestTypeEnum.SHA_1,
           digest='8cdb09364147aed879d12c68d615f98af5900b73'
       )],
   )
   domain_create = epp.domain.create(domain_create_params)

   # Renew a domain name
   renew_domain = epp.domain.renew(domain_name='example-1.nz', expiry_date=date(2024, 2, 23), period=2)

PyEPP CLI
---------
PyEPP also has a command line interface that allows the user to interact with the registry system.

.. code:: text

    Usage: pyepp [OPTIONS] COMMAND [ARGS]...

      A command line interface to work with PyEpp library.

    Options:
      -p, --profile TEXT              Configuration profile name from config.ini
                                      (e.g. ote, prod).
      -c, --config-file PATH          Explicit path to config.ini file.
      --server TEXT
      --port TEXT
      --user TEXT
      --password TEXT
      --new-password TEXT             Rotate the account login password on this
                                      session via the <newPW> element (RFC
                                      5730). One-shot: applied on the first
                                      successful login.
      --prompt-new-password           Read and confirm the new password privately.
      --client-cert TEXT
      --client-key TEXT
      --extension TEXT                The extension to be loaded for the EPP
                                      command.
      -o, --output-format [XML|OBJECT|MIN|TABLE]
                                      [default: XML]
      --no-pretty
      --dry-run
      -f, --file FILENAME             If provided, the output will be written in
                                      the file.
      -v, --verbose
      -d, --debug
      --timeout FLOAT                 Socket connection and transmission timeout
                                      in seconds.
      --version                       Show the version and exit.
      -h, --help                      Show this message and exit.

    Commands:
      contact  To work with Contact objects in the registry.
      domain   To work with Domain name objects in the registry.
      hello    Sends a hello command to the server and receives the Greeting...
      host     To work with Host objects in the registry.
      poll     To manage registry service messages.
      profile  Manage and inspect EPP configuration profiles.
      run      Receive an XML file containing an EPP XML command and execute it.
      shell    Start an interactive EPP shell session with a persistent connection.

Configuration Profiles
----------------------
PyEPP supports AWS CLI-style profiles in ``~/.pyepp/config.ini``:

.. code:: ini

    [default]
    port = 700
    output_format = TABLE

    [profile ote]
    server = epp.ote.registry.net.nz
    user = test_registrar
    password = secret_ote_pass
    extensions = urn:ietf:params:xml:ns:secDNS-1.1

You can inspect and execute commands with profiles directly:

.. code:: sh

    # List all profiles
    pyepp profile list

    # Show profile details
    pyepp profile show ote

    # Run commands with a profile
    pyepp -p ote domain check example.nz

    # Or launch an interactive shell session with persistent connection
    pyepp -p ote shell

.. toctree::
   :maxdepth: 2
   :caption: Contents:

   Home <self>
   cli
   api

