CLI
=============

PyEPP comes with a command line interface that allows the user to interact with the registry system. It will be installed
with the main library.

.. code-block:: text

    sh> pip install pyepp

Rotating a password
-------------------

Use a profile with the current credentials for a registry that supports password
rotation. The CLI validates the command, then asks you to enter the new password
twice without echoing it before connecting to the registry. Use 6 to 16 characters
valid in XML 1.0 with no leading, trailing or repeated spaces, tabs or line breaks.

.. code-block:: console

    $ pyepp -p ote --prompt-new-password shell

The CLI requests the change on login. Update the stored profile password after
rotation. Passing a value directly with ``--new-password`` can expose it in
shell history and process listings. The two options are mutually exclusive.

If the login reply is lost, the shell stops automatic login attempts to avoid
locking the account. Verify the active password with the registry, update the
profile, then run ``use ote`` to reload it or restart with verified credentials.

If the new password fails validation at shell startup, run ``reconnect`` to
try again. Ctrl+C at the startup prompt cancels the invocation.

Running raw XML
---------------

Before a live login, ``pyepp run`` checks that the UTF-8 document contains
one message inside ``<epp>`` in the ``urn:ietf:params:xml:ns:epp-1.0`` namespace.
Documents with a DTD are rejected. The CLI accepts three message types.

- A ``<command>`` starts with one recognized EPP operation. Only an optional
  ``<extension>`` and an optional ``<clTRID>`` may follow, in that order. A
  transaction ID must contain 3 to 64 characters after whitespace normalization.
- An empty ``<hello/>`` returns the registry greeting without logging in or
  requesting a password change.
- An ``<extension>`` contains one or more child elements from other namespaces.
  This also applies to extensions inside a command.

The CLI checks the request against a bundled schema before connecting.
Live ``run`` handles login automatically and rejects an explicit ``<login>``
command. Use ``--dry-run`` to preview login XML. The registry validates
object-specific and extension payloads after login.

When ``-f`` redirects results to a file, prompts, warnings and errors still
go to standard error.

Dry-run previews mask login passwords and bare ``<pw>`` fragments. If XML
containing login or password markers cannot be parsed, the entire preview
and debug payload are redacted. XML with a DTD is also redacted.
In non-login previews, passwords directly
inside ``<authInfo>`` remain visible. Debug logs mask those passwords too.
Simulated credentials and extensions stay out of live sessions.

How to get help
---------------
To see the help page:

.. code-block:: text

    sh> pyepp -h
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

And to get help for a specific command:

.. code-block:: text

    sh> pyepp contact create -h
    Usage: pyepp contact create [OPTIONS] CONTACT_ID

      Creates a new contact in the registry.

      CONTACT_ID: A unique contact id

    Options:
      --email TEXT                  [required]
      --name TEXT                   [required]
      --city TEXT                   [required]
      --country-code TEXT           [required]
      --type [loc|int]              Postal info type (loc: localized, int:
                                    international)  [default: loc]
      --organization TEXT
      --street-1 TEXT
      --street-2 TEXT
      --street-3 TEXT
      --province TEXT
      --postal-code TEXT
      --phone TEXT
      --fax TEXT
      --password TEXT
      --client-transaction-id TEXT
      -h, --help                    Show this message and exit.

Enable shell autocomplete
-------------------------
To enable shell autocompletion for your shell follow the below commands:

Zsh
^^^^
.. code-block:: text

    mkdir -p ~/.pyepp
    _PYEPP_COMPLETE=zsh_source pyepp > ~/.pyepp/shell-complete.zsh

Source the file in ``~/.zshrc``.

.. code-block:: text

    . ~/.pyepp/shell-complete.zsh

Bash
^^^^
.. code-block:: text

    mkdir -p ~/.pyepp
    _PYEPP_COMPLETE=bash_source pyepp > ~/.pyepp/shell-complete.bash

Source the file in ``~/.bashrc``.

.. code-block:: text

    . ~/.pyepp/shell-complete.bash

How to configure
----------------
The epp server configuration and credentials can be passed to the cli in three different ways. It can be done either
through the command line options, environment variables or a config file.

NOTE: Client certificate and key are optional and only required if the server requires client authentication.

Command line options
^^^^^^^^^^^^^^^^^^^^
The server configuration and credentials can be passed to the cli by command line options:

.. code-block:: text

    sh> pyepp --server epp.test.net.nz \
        --port 700 \
        --timeout 10.0 \
        --user epp_user \
        --password SecurePassWord \
        --client-key /path/to/epp.key.pem \
        --client-cert /path/to/epp.crt \
        contact info ehsan-contact-1

Environment variables
^^^^^^^^^^^^^^^^^^^^^
The below environment variables can be used to pass the epp server configuration and credentials to the cli. By using
this way you don't have to pass the parameters for running each command.

.. code-block:: text

    PYEPP_SERVER=epp.test.net.nz
    PYEPP_PORT=700
    PYEPP_USER=epp_user
    PYEPP_PASSWORD=SecurePassWord
    PYEPP_CLIENT_CERT=/path/to/epp.crt
    PYEPP_CLIENT_KEY=/path/to/epp.key.pem
    PYEPP_TIMEOUT=10.0
    PYEPP_OUTPUT_FORMAT=XML

Config file
^^^^^^^^^^^
To configure the cli by a config file first the config file should be created in the below paths based on the operating
system:

.. code-block:: text

    Mac OS X (POSIX) and Unix (POSIX):
      ~/.pyepp/config.ini
    Windows (not roaming):
      C:\Users\<user>\AppData\Local\pyepp\config.ini

Then add the below lines to the file:

.. code-block:: ini

    [pyepp]
    server = epp.test.net.nz
    port = 700
    timeout = 10.0
    user = epp_user
    password = SecurePassWord
    client_cert = /path/to/epp.crt
    client_key = /path/to/epp.key.pem
    output_format = XML 

Examples
---------------

contact
^^^^^^^^^^^

.. code-block:: text

    sh> pyepp contact create sh8014 --email jdoe@example.com --name Jonh --city Dulles --country-code US
        <?xml version="1.0" encoding="utf-8"?>
        <epp xmlns="urn:ietf:params:xml:ns:epp-1.0" xmlns:contact="urn:ietf:params:xml:ns:contact-1.0" xmlns:domain="urn:ietf:params:xml:ns:domain-1.0" xmlns:host="urn:ietf:params:xml:ns:host-1.0" xmlns:rgp="urn:ietf:params:xml:ns:rgp-1.0" xmlns:secDNS="urn:ietf:params:xml:ns:secDNS-1.1">
         <response>
          <result code="1000">
           <msg>
            Command completed successfully
           </msg>
          </result>
          <resData>
           <contact:creData>
            <contact:id>
             sh8014
            </contact:id>
            <contact:crDate>
             2024-04-12T00:41:59.977Z
            </contact:crDate>
           </contact:creData>
          </resData>
          <trID>
           <clTRID>
            09ac2c26-63f4-4aaf-8574-1add9e620044
           </clTRID>
           <svTRID>
            CIRA-000232270901-0000000002
           </svTRID>
          </trID>
         </response>
        </epp>

.. code-block:: text

    sh> pyepp -o OBJECT contact check sh8014
        EppResultData(code=1000,
                      message='Command completed successfully',
                      raw_response='<?xml version="1.0" encoding="UTF-8"?>\n<epp xmlns'
                                   ':host="urn:ietf:params:xml:ns:host-1.0" xmlns:se'
                                   'cDNS="urn:ietf:params:xml:ns:secDNS-1.1" xmlns:r'
                                   'gp="urn:ietf:params:xml:ns:rgp-1.0" xmlns="urn:i'
                                   'etf:params:xml:ns:epp-1.0" xmlns:contact="urn:ie'
                                   'tf:params:xml:ns:contact-1.0" xmlns:domain="urn:'
                                   'ietf:params:xml:ns:domain-1.0">\n    <response>\n'
                                   '        <result code="1000">\n            <msg>Co'
                                   'mmand completed successfully</msg>\n        </res'
                                   'ult>\n        <resData>\n            <contact:chkD'
                                   'ata>\n                <contact:cd>\n              '
                                   '      <contact:id avail="false">sh8014</contact:'
                                   'id>\n                    <contact:reason>Selected'
                                   ' contact ID is not available</contact:reason>\n  '
                                   '              </contact:cd>\n            </contac'
                                   't:chkData>\n        </resData>\n        <trID>\n'
                                   '            <clTRID>32ebe5a8-225b-4829-a8e0-aa1a'
                                   '10602138</clTRID>\n            <svTRID>CIRA-00023'
                                   '2306101-0000000002</svTRID>\n        </trID>\n   '
                                   ' </response>\n</epp>',
                      result_data={'sh8014': {'avail': False,
                                              'reason': 'Selected contact ID is not '
                                                        'available'}},
                      reason=None,
                      client_transaction_id='32ebe5a8-225b-4829-a8e0-aa1a10602138',
                      server_transaction_id='CIRA-000232306101-0000000002',
                      repository_object_id=None)

.. code-block:: text

    # Standard contact update (omitted streets are not sent):
    sh> pyepp contact update sh8014 --street-1 "123 Main St" --city Dulles --country-code US

    # Explicitly clearing secondary street lines in registries requiring empty tags (e.g. CentralNic):
    sh> pyepp contact update sh8014 --street-1 "123 Main St" --street-2 "" --street-3 "" --city Dulles --country-code US

.. note::
   Street options in CLI are strictly positional. You cannot pass ``--street-2`` or ``--street-3``
   if the preceding street lines are omitted. To modify or clear a later line, always supply
   the preceding lines as well.

domain
^^^^^^^^^^^

.. code-block:: text

    sh> pyepp --no-pretty domain check test.nz
        <?xml version="1.0" encoding="UTF-8"?>
        <epp xmlns:host="urn:ietf:params:xml:ns:host-1.0" xmlns:secDNS="urn:ietf:params:xml:ns:secDNS-1.1" xmlns:rgp="urn:ietf:params:xml:ns:rgp-1.0" xmlns="urn:ietf:params:xml:ns:epp-1.0" xmlns:contact="urn:ietf:params:xml:ns:contact-1.0" xmlns:domain="urn:ietf:params:xml:ns:domain-1.0">
            <response>
                <result code="1000">
                    <msg>Command completed successfully</msg>
                </result>
                <resData>
                    <domain:chkData>
                        <domain:cd>
                            <domain:name avail="false">test.nz</domain:name>
                            <domain:reason>Registered</domain:reason>
                        </domain:cd>
                    </domain:chkData>
                </resData>
                <trID>
                    <clTRID>46c89b2a-617f-4d44-a2c1-340aa20a1358</clTRID>
                    <svTRID>CIRA-000232247104-0000000002</svTRID>
                </trID>
            </response>
        </epp>


.. code-block:: text

    sh> pyepp -o MIN domain check test.co.nz 
        {'test.co.nz': {'avail': False, 'reason': 'Registered'}}

host
^^^^^^^^^^^

.. code-block:: text

    sh> pyepp host info test.co.nz
        <?xml version="1.0" encoding="utf-8"?>
        <epp xmlns="urn:ietf:params:xml:ns:epp-1.0" xmlns:contact="urn:ietf:params:xml:ns:contact-1.0" xmlns:domain="urn:ietf:params:xml:ns:domain-1.0" xmlns:host="urn:ietf:params:xml:ns:host-1.0" xmlns:rgp="urn:ietf:params:xml:ns:rgp-1.0" xmlns:secDNS="urn:ietf:params:xml:ns:secDNS-1.1">
         <response>
          <result code="2303">
           <msg>
            Object does not exist
           </msg>
           <extValue>
            <value>
             <ciraCode>
              6010
             </ciraCode>
            </value>
            <reason>
             Host does not exist
            </reason>
           </extValue>
          </result>
          <trID>
           <clTRID>
            7bc656f8-32f0-42d3-ba55-79192cd3b654
           </clTRID>
           <svTRID>
            CIRA-000232224702-0000000002
           </svTRID>
          </trID>
         </response>
    </epp>

.. code-block:: text

    sh> pyepp --dry-run host info test.co.nz
        <?xml version="1.0" encoding="UTF-8" standalone="no"?>
        <epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
         <command>
           <info>
             <host:info xmlns:host="urn:ietf:params:xml:ns:host-1.0">
               <host:name>test.co.nz</host:name>
             </host:info>
           </info>
           <clTRID>dab02e31-5658-44c4-bbd5-ff66b88539b5</clTRID>
         </command>
        </epp>

poll
^^^^^^^^^^^

.. code-block:: text

    sh> pyepp poll request
        <?xml version="1.0" encoding="utf-8"?>
        <epp xmlns="urn:ietf:params:xml:ns:epp-1.0" xmlns:contact="urn:ietf:params:xml:ns:contact-1.0" xmlns:domain="urn:ietf:params:xml:ns:domain-1.0" xmlns:host="urn:ietf:params:xml:ns:host-1.0" xmlns:rgp="urn:ietf:params:xml:ns:rgp-1.0" xmlns:secDNS="urn:ietf:params:xml:ns:secDNS-1.1">
         <response>
          <result code="1301">
           <msg>
            Command completed successfully; ack to dequeue
           </msg>
          </result>
          <msgQ count="5" id="12345">
           <qDate>
            2024-04-12T00:41:59.977Z
           </qDate>
           <msg>
            Transfer requested.
           </msg>
          </msgQ>
          <trID>
           <clTRID>
            poll-req-1234
           </clTRID>
           <svTRID>
            CIRA-000232270901-0000000003
           </svTRID>
          </trID>
         </response>
        </epp>

.. code-block:: text

    sh> pyepp poll acknowledge 12345
        <?xml version="1.0" encoding="utf-8"?>
        <epp xmlns="urn:ietf:params:xml:ns:epp-1.0" xmlns:contact="urn:ietf:params:xml:ns:contact-1.0" xmlns:domain="urn:ietf:params:xml:ns:domain-1.0" xmlns:host="urn:ietf:params:xml:ns:host-1.0" xmlns:rgp="urn:ietf:params:xml:ns:rgp-1.0" xmlns:secDNS="urn:ietf:params:xml:ns:secDNS-1.1">
         <response>
          <result code="1000">
           <msg>
            Command completed successfully
           </msg>
          </result>
          <msgQ count="4" id="12345"/>
          <trID>
           <clTRID>
            poll-ack-12345
           </clTRID>
           <svTRID>
            CIRA-000232270901-0000000004
           </svTRID>
          </trID>
         </response>
        </epp>

profile
^^^^^^^

Configuration profiles allow defining registry connections and credentials in ``~/.pyepp/config.ini``
(similar to AWS CLI profiles). Settings in ``[default]`` are inherited by named profiles (``[profile <name>]``
or ``[<name>]``).

To list all configured profiles:

.. code-block:: text

    sh> pyepp profile list
    Profile  Server                   Port  User            Output Format
    ---------------------------------------------------------------------
    default  -                        700   -               TABLE
    ote      epp.ote.registry.net.nz  700   test_registrar  TABLE
    prod     epp.registry.net.nz      700   prod_registrar  XML

To inspect profile settings (passwords are masked by default):

.. code-block:: text

    sh> pyepp profile show ote
    Profile: ote
      Server:        epp.ote.registry.net.nz
      Port:          700
      User:          test_registrar
      Password:      ********
      Client Cert:   None
      Client Key:    None
      Extensions:    urn:ietf:params:xml:ns:secDNS-1.1
      Output Format: TABLE
      No Pretty:     False
      Dry Run:       False
      Timeout:       None

To display cleartext secrets, pass ``--show-secrets``:

.. code-block:: text

    sh> pyepp profile show ote --show-secrets

To execute any command using a specific profile:

.. code-block:: text

    sh> pyepp -p ote domain check example.nz

shell
^^^^^

The ``shell`` command starts a colorized interactive REPL session that connects and logs in once, reusing the
persistent EPP session across commands.

Terminal Layout & Navigation
""""""""""""""""""""""""""""

The interactive shell features a pinned 4-row bottom dock framed by horizontal divider lines:

- **Pinned Bottom Dock**: Keeps the input prompt (``pyepp>``) and live status bar anchored to the bottom rows of the terminal screen at all times.
- **Scrollable Output Viewport**: Uses standard VT100/ANSI scrolling margins (``DECSTBM``) so that all command outputs scroll upward in the upper terminal region with full native terminal scrollback preservation.
- **Smooth Execution Transitions**: Pressing ``Enter`` executes commands in-place without cursor jumps or extra blank lines while network requests are in flight, transitioning output into the scrollable viewport as responses arrive.
- **Live Status Bar**: Displays real-time session diagnostics:

  - Connection indicator: ``● connected`` (green), ``○ disconnected`` (red), or ``● dry-run`` (yellow)
  - Active profile name (``profile: <name>``)
  - Endpoint and credentials (``user@server:port``)
  - Active output format (``format: XML|OBJECT|MIN|TABLE``)
  - Pretty-print status (``pretty: on|off``)
  - Optional telemetry badges: ``debug: on`` when debug logging is active, pending poll queue count (``✉ poll: <N>``), and round-trip execution latency (``last: <N>ms``).

Built-in Shell Features & Commands
""""""""""""""""""""""""""""""""""

- **Interactive Tab Auto-Completion**: Readline Tab and double-Tab auto-completion for top-level commands, subcommands, profile names (``use <TAB>``, ``profile use <TAB>``), option flags (e.g. ``domain update --<TAB>``), and settings. Candidate listings are rendered cleanly above the dock inside the scrollable region without disrupting the prompt or status bar.
- **Prefix History Search & Bang Expansion**: Up and Down arrow keys perform prefix-aware history searches (e.g. typing ``domain`` and pressing Up filters prior ``domain`` commands), while an empty prompt navigates history sequentially. Built-in ``history [count]`` (alias ``hist``), ``!!`` (re-run previous command), and ``!<N>`` (re-run command by index). Non-sensitive history is persisted in ``~/.pyepp/history`` (owner-only ``0600`` permissions) with automatic scrubbing of ``--password``, ``--pass``, and ``--show-secrets``.
- **Mid-Session Profile Switching**: Switch registry endpoints on the fly via ``use <profile>`` or ``profile use <profile>``. The shell cleanly logs out of the current registry, validates the target profile, connects, authenticates, and updates the status bar atomically.
- **Runtime Session Settings**:

  - ``set output-format <XML|OBJECT|MIN|TABLE>``: Change response format for subsequent commands.
  - ``set pretty <on|off>``: Toggle XML pretty-printing.
  - ``set dry-run <on|off>``: Dynamically toggle dry-run mode (switches between simulated execution and a live authenticated connection).
    Starting the shell in dry-run mode discards ``--new-password``, even if you later enable a live connection.
  - ``set debug <on|off>``: Toggle debug logging and raw XML payload diagnostics on the fly.
  - ``unset <debug|dry-run|pretty>``: Convenience command to disable boolean session settings.

- **Response Re-Formatting & Export**:

  - ``last [XML|OBJECT|MIN|TABLE]``: Re-display the most recent command response in any supported format without re-querying the registry.
  - ``save <filepath> [XML|OBJECT|MIN|TABLE]``: Save the last response to a file on disk.

- **Session Control & Diagnostics**:

  - ``status`` (alias ``st``): Display detailed session parameters, connection health, loaded EPP extensions, poll queue count, and execution latency.
  - ``reconnect``: Reconnect and re-authenticate the active session after network drops or timeouts.
  - ``clear``: Clear the upper terminal screen buffer and re-anchor the bottom dock while retaining command history.
  - ``help [command]`` or ``? [command]``: Display shell overview or detailed subcommand help.
  - ``exit``, ``quit``, or ``q`` (or ``Ctrl+D``): Safely log out and terminate the shell session.

Example Shell Session
""""""""""""""""""""""

.. code-block:: text

    sh> pyepp -p ote shell
      ____        _____ ____  ____
     |  _ \ _   _| ____|  _ \|  _ \
     | |_) | | | |  _| | |_) | |_) |
     |  __/| |_| | |___|  __/|  __/
     |_|    \__, |_____|_|   |_|
            |___/

    Interactive EPP Shell (v0.5.0) - Type help for commands, exit to quit.

    Connected and logged in as test_registrar@epp.ote.registry.net.nz:700

    ────────────────────────────────────────────────────────────────────────────────
    pyepp> domain check example.nz
    ────────────────────────────────────────────────────────────────────────────────
     ● connected │ profile: ote │ test_registrar@epp.ote.registry.net.nz:700 │ format: TABLE │ pretty: on │ last: 42ms

    +------------+-----------+--------+
    | Domain     | Available | Reason |
    +------------+-----------+--------+
    | example.nz | True      | None   |
    +------------+-----------+--------+

    ────────────────────────────────────────────────────────────────────────────────
    pyepp> last XML
    ────────────────────────────────────────────────────────────────────────────────
     ● connected │ profile: ote │ test_registrar@epp.ote.registry.net.nz:700 │ format: TABLE │ pretty: on │ last: 42ms

    pyepp> save /tmp/check_example.xml XML
    Saved last response to /tmp/check_example.xml.

    pyepp> use prod
    Switched to profile 'prod'.
    Connected and logged in as prod_registrar@epp.registry.net.nz:700

    pyepp> exit
    Exiting shell...
