"""
Executable cli module.
"""

import os
import logging
import math
from typing import Optional

import click

from pyepp.epp import validate_new_password
from pyepp.cli.host import host_group
from pyepp.cli import cli
from pyepp.cli.contact import contact_group
from pyepp.cli.domain import domain_group
from pyepp.cli.poll import poll_group
from pyepp.cli.profile import profile_group
from pyepp.cli.shell import shell_command
from pyepp.cli import utils

logging.basicConfig(level=logging.ERROR)

CONTEXT_SETTINGS = {"help_option_names": ["-h", "--help"]}

APP_NAME = "pyepp"

VALID_OUTPUT_FORMATS = ("XML", "OBJECT", "MIN", "TABLE")

# Stores any error encountered while loading the implicit default profile during
# module initialization so pyepp_cli can surface it at invocation time instead of
# silently discarding default profile settings (such as dry_run=true).
_CONFIG_LOAD_ERROR: Optional[Exception] = None


def _get_option_env_var(field_name: str) -> str:
    """Return the corresponding PYEPP_* environment variable name for a CLI field."""
    return f"PYEPP_{field_name.upper()}"


def load_config(config_file=None, profile=None):
    """
    Loads configuration settings from config.ini into context settings.
    Supports AWS CLI style profiles: inherits from [default] (or legacy [pyepp]).

    :param config_file: Optional explicit path to configuration file (e.g. for testing).
    :param profile: Optional profile name to load.
    """
    global _CONFIG_LOAD_ERROR  # pylint: disable=global-statement
    from pyepp.profiles import (  # pylint: disable=import-outside-toplevel
        load_profile,
        get_default_config_path,
    )

    _CONFIG_LOAD_ERROR = None
    cfg = config_file or get_default_config_path()
    prof_name = profile or os.environ.get("PYEPP_PROFILE", "default")
    try:
        prof = load_profile(prof_name, config_file=cfg)
    except Exception as ex:  # pylint: disable=broad-exception-caught
        prof = None
        _CONFIG_LOAD_ERROR = ex

    if prof:
        # Sanitize output_format before placing into default_map. Click validates
        # default_map choices prior to command execution; an invalid choice here
        # would block commands like 'pyepp -c valid.ini' or 'pyepp profile list'.
        raw_fmt = getattr(prof, "output_format", None)
        fmt = str(raw_fmt).upper() if raw_fmt else "XML"
        if fmt not in VALID_OUTPUT_FORMATS:
            fmt = "XML"

        d_map = {
            "server": prof.server,
            "port": prof.port,
            "client_cert": prof.client_cert,
            "client_key": prof.client_key,
            "user": prof.user,
            "password": prof.password,
            "output_format": fmt,
            "no_pretty": prof.no_pretty,
            "dry_run": prof.dry_run,
        }
        if prof.timeout is not None:
            d_map["timeout"] = prof.timeout
        if prof.extensions:
            d_map["extension"] = tuple(prof.extensions)

        # Only populate keys into default_map when the corresponding PYEPP_*
        # environment variable is NOT set in os.environ. This ensures environment
        # variables reliably take precedence over configuration file defaults.
        CONTEXT_SETTINGS["default_map"] = {
            k: v
            for k, v in d_map.items()
            if _get_option_env_var(k) not in os.environ
        }
    else:
        CONTEXT_SETTINGS["default_map"] = (
            {} if "PYEPP_OUTPUT_FORMAT" in os.environ else {"output_format": "XML"}
        )


load_config()


def _validate_profile_output_format(ctx, raw_fmt):
    """Validate profile output_format against allowed choices, raising BadParameter if invalid."""
    if raw_fmt is None:
        return "XML"
    fmt_upper = str(raw_fmt).upper()
    if fmt_upper not in VALID_OUTPUT_FORMATS:
        if ctx.invoked_subcommand != "profile":
            allowed = ", ".join(f"'{f.lower()}'" for f in VALID_OUTPUT_FORMATS)
            raise click.BadParameter(
                f"'{raw_fmt}' is not one of {allowed}.",
                ctx=ctx,
                param_hint="'-o' / '--output-format'",
            )
        return raw_fmt
    return fmt_upper


def _resolve_profile_options(ctx, active_profile, config_file, current_values):
    """Resolve configuration profile options and override default/unspecified parameters."""
    from pyepp.profiles import (  # pylint: disable=import-outside-toplevel
        ProfileNotFoundError,
        load_profile,
    )

    try:
        prof = load_profile(active_profile or "default", config_file=config_file)
    except ProfileNotFoundError as ex:
        # Allow 'profile' commands and 'shell' (when no explicit profile was requested)
        # to proceed even if a [default] profile does not exist in config.ini.
        if ctx.invoked_subcommand != "profile" and not (
            ctx.invoked_subcommand == "shell" and not active_profile
        ):
            raise click.ClickException(str(ex)) from ex
        return current_values
    except Exception as ex:  # pylint: disable=broad-exception-caught
        # Surface validation errors (such as malformed timeout paired with
        # dry_run=true) for all non-'profile' commands including 'shell'.
        if ctx.invoked_subcommand != "profile":
            raise click.ClickException(str(ex)) from ex
        return current_values

    updated = dict(current_values)

    # Profile settings must only override options whose parameter source is
    # DEFAULT, DEFAULT_MAP, or None. Explicit values from CLI flags (COMMANDLINE)
    # and environment variables (ENVIRONMENT) take precedence over profile values.
    # This prevents profiles from clobbering environment variables or wiping
    # credentials supplied via the environment when not specified in the profile.
    overridable_sources = (
        click.core.ParameterSource.DEFAULT,
        click.core.ParameterSource.DEFAULT_MAP,
        None,
    )

    for field_name in (
        "server",
        "port",
        "user",
        "password",
        "client_cert",
        "client_key",
        "timeout",
    ):
        # Environment variables take precedence over profile configuration
        if _get_option_env_var(field_name) in os.environ:
            continue

        if ctx.get_parameter_source(field_name) in overridable_sources:
            val = getattr(prof, field_name, None)
            if val is not None or config_file is not None or active_profile is not None:
                updated[field_name] = val

    # Validate output_format from the loaded profile against allowed choices.
    # Click Choice validation occurs prior to pyepp_cli execution, so dynamically
    # resolved profile options must be explicitly validated here.
    if _get_option_env_var("output_format") not in os.environ and ctx.get_parameter_source(
        "output_format"
    ) in overridable_sources:
        updated["output_format"] = _validate_profile_output_format(
            ctx, getattr(prof, "output_format", None)
        )

    if _get_option_env_var("extension") not in os.environ and ctx.get_parameter_source(
        "extension"
    ) in overridable_sources:
        updated["extension"] = (
            tuple(prof.extensions) if prof.extensions else None
        )

    # Apply boolean profile options unconditionally when not explicitly set via
    # CLI flags or environment variables. This allows profiles to override
    # default_map values (e.g. setting dry_run=False when [default] has dry_run=True).
    if ctx.get_parameter_source("dry_run") in overridable_sources:
        updated["dry_run"] = bool(prof.dry_run)

    if ctx.get_parameter_source("no_pretty") in overridable_sources:
        updated["no_pretty"] = bool(prof.no_pretty)

    return updated


def _validate_timeout(
    _ctx: click.Context, _param: click.Parameter, value: Optional[float]
) -> Optional[float]:
    """Validate that --timeout is a finite positive number when provided."""
    # click.FloatRange permits 'inf' and 'nan'; reject them here so Click
    # reports a clean parameter error instead of failing later in EppCommunicator.
    if value is not None and (not math.isfinite(value) or value <= 0):
        raise click.BadParameter("must be a finite positive number.")
    return value


def _validate_new_password(
    _ctx: click.Context, _param: click.Parameter, value: Optional[str]
) -> Optional[str]:
    """Validate a supplied rotation before opening a connection."""
    if value is not None:
        try:
            validate_new_password(value)
        except ValueError as exc:
            raise click.BadParameter(str(exc)) from exc
    return value


def _resolve_new_password(
    command: Optional[str], dry_run: bool, new_password: Optional[str], prompt: bool
) -> tuple[Optional[str], bool]:
    """Discard rotation options for commands that cannot authenticate."""
    if not new_password and not prompt:
        return None, False
    if new_password and prompt:
        raise click.UsageError("Use only one of --new-password and --prompt-new-password.")

    option = "--prompt-new-password" if prompt else "--new-password"
    if command in ("hello", "profile"):
        click.echo(
            f"Warning: '{command}' does not authenticate, so {option} has no effect for this command.",
            err=True,
        )
        return None, False
    if dry_run:
        click.echo(
            f"Warning: --dry-run does not contact the server, so {option} has no effect.",
            err=True,
        )
        return None, False
    return new_password, prompt


@click.group(name="pyepp", context_settings=CONTEXT_SETTINGS)
@click.option(
    "-p",
    "--profile",
    "profile",
    envvar="PYEPP_PROFILE",
    required=False,
    help="Configuration profile name from config.ini (e.g. ote, prod).",
)
@click.option(
    "-c",
    "--config-file",
    "config_file",
    type=click.Path(),
    envvar="PYEPP_CONFIG_FILE",
    required=False,
    help="Explicit path to config.ini file.",
)
@click.option("--server", envvar="PYEPP_SERVER", required=False)
@click.option("--port", envvar="PYEPP_PORT", required=False)
@click.option("--user", envvar="PYEPP_USER", required=False)
@click.option("--password", envvar="PYEPP_PASSWORD", required=False)
@click.option(
    "--new-password",
    "new_password",
    required=False,
    callback=_validate_new_password,
    # A stored option could repeat rotation on subsequent invocations.
    help=(
        "Rotate the account login password on this session via the <newPW> "
        "element (RFC 5730). One-shot: applied on the first successful login."
    ),
)
@click.option(
    "--prompt-new-password",
    is_flag=True,
    help="Read and confirm the new password privately.",
)
@click.option("--client-cert", envvar="PYEPP_CLIENT_CERT", required=False)
@click.option("--client-key", envvar="PYEPP_CLIENT_KEY", required=False)
@click.option(
    "--extension",
    envvar="PYEPP_EXTENSION",
    required=False,
    help="The extension to be loaded for the EPP command.",
    multiple=True,
)
@click.option(
    "-o",
    "--output-format",
    "output_format",
    envvar="PYEPP_OUTPUT_FORMAT",
    show_default=True,
    default="XML",
    type=click.Choice(list(VALID_OUTPUT_FORMATS), case_sensitive=False),
)
@click.option("--no-pretty", is_flag=True, show_default=True, default=False)
@click.option("--dry-run", is_flag=True, show_default=True, default=False)
@click.option(
    "-f",
    "--file",
    type=click.File("wb"),
    help="If provided, the output will be written in the file.",
    default=None,
)
@click.option("-v", "--verbose", is_flag=True, show_default=True, default=False)
@click.option("-d", "--debug", is_flag=True, show_default=True, default=False)
@click.option(
    "--timeout",
    envvar="PYEPP_TIMEOUT",
    type=click.FloatRange(min=0, min_open=True),
    callback=_validate_timeout,
    required=False,
    help="Socket connection and transmission timeout in seconds.",
)
@click.version_option()
@click.pass_context
# pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals,too-many-branches
def pyepp_cli(
    ctx,
    profile,
    config_file,
    server,
    port,
    client_cert,
    client_key,
    user,
    password,
    new_password,
    prompt_new_password,
    extension,
    output_format,
    no_pretty,
    dry_run,
    file,
    verbose,
    debug,
    timeout=None,
):
    """A command line interface to work with PyEpp library."""
    active_profile = profile or os.environ.get("PYEPP_PROFILE")
    if active_profile or config_file:
        resolved = _resolve_profile_options(
            ctx,
            active_profile,
            config_file,
            {
                "server": server,
                "port": port,
                "user": user,
                "password": password,
                "client_cert": client_cert,
                "client_key": client_key,
                "extension": extension,
                "output_format": output_format,
                "dry_run": dry_run,
                "no_pretty": no_pretty,
                "timeout": timeout,
            },
        )
        server = resolved["server"]
        port = resolved["port"]
        user = resolved["user"]
        password = resolved["password"]
        client_cert = resolved["client_cert"]
        client_key = resolved["client_key"]
        extension = resolved["extension"]
        output_format = resolved["output_format"]
        dry_run = resolved["dry_run"]
        no_pretty = resolved["no_pretty"]
        timeout = resolved.get("timeout")
    elif ctx.invoked_subcommand != "profile":
        # Validate the implicit default profile at invocation time (including
        # shell mode, which can open a live connection) so invalid settings such
        # as malformed timeout causing load_config() to drop dry_run=true are
        # surfaced rather than silently ignored.
        if _CONFIG_LOAD_ERROR is not None:
            raise click.ClickException(str(_CONFIG_LOAD_ERROR)) from _CONFIG_LOAD_ERROR
        from pyepp.profiles import load_profile  # pylint: disable=import-outside-toplevel

        try:
            load_profile("default")
        except Exception as ex:  # pylint: disable=broad-exception-caught
            raise click.ClickException(str(ex)) from ex

    if ctx.invoked_subcommand not in ("profile", "shell"):
        missing = []
        if not server:
            missing.append("--server")
        if not port:
            missing.append("--port")
        if not user:
            missing.append("--user")
        if not password:
            missing.append("--password")
        if missing:
            raise click.UsageError(
                f"Missing required parameter(s): {', '.join(missing)}. "
                f"Provide via CLI flags, environment variables, or a profile in config.ini."
            )

    new_password, prompt_new_password = _resolve_new_password(
        ctx.invoked_subcommand, dry_run, new_password, prompt_new_password
    )

    if new_password or prompt_new_password:
        # Make warnings visible only for the lifetime of this CLI invocation.
        logger = logging.getLogger("pyepp.rotation")
        previous_level = logger.level
        ctx.call_on_close(lambda: logger.setLevel(previous_level))
        logger.setLevel(logging.WARNING)

    ctx.obj = cli.PyEppCli(
        server,
        port,
        client_cert,
        client_key,
        user,
        password,
        extension,
        output_format,
        no_pretty,
        dry_run,
        new_password=new_password,
        prompt_new_password=prompt_new_password,
        profile_name=active_profile,
        config_file=config_file,
        debug=debug,
        verbose=verbose,
        timeout=timeout,
    )

    if verbose:
        logging.getLogger().setLevel(level=logging.INFO)
    if debug:
        logging.getLogger().setLevel(level=logging.DEBUG)

    utils.OUTPUT_FILE = file


@click.command("run")
@click.argument("xml", type=click.File("rb"))
@click.pass_context
def run_xml(ctx, xml):
    """Receive an XML file containing an EPP XML command and execute it.

    XML: path to an XML file
    """
    xml_command = xml.read()
    try:
        command = xml_command.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise click.UsageError("Expected a UTF-8 EPP command.") from exc
    result = ctx.obj.execute(command)
    utils.echo(result)


@click.command("hello")
@click.pass_context
def hello(ctx):
    """Sends a hello command to the server and receives the Greeting response."""
    greeting = ctx.obj.hello()
    utils.echo(greeting)


pyepp_cli.add_command(run_xml)
pyepp_cli.add_command(contact_group)
pyepp_cli.add_command(domain_group)
pyepp_cli.add_command(host_group)
pyepp_cli.add_command(poll_group)
pyepp_cli.add_command(hello)
pyepp_cli.add_command(profile_group)
pyepp_cli.add_command(shell_command)
