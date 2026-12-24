"""The commands of server.py."""

from __future__ import annotations

import gc
import sys

from hacknplan_mcp.errors import SettingsError, UserFacingError
from hacknplan_mcp.settings import CONFIG_FILE, Settings

USAGE = """\
python3 server.py                   run the server (systemd does this for you)
python3 server.py check             test config.ini and the connection
python3 server.py permissions       print the permissions as text for config.ini
python3 server.py webserver nginx   print the settings for nginx, apache or caddy"""

# Python looks for unused objects that refer to each other after this many new objects.
# This program hardly has any. With Python's own value (700 to 2000), it would look
# several times while reading one page of tasks, and find nothing
OBJECTS_BETWEEN_CLEANUPS = 20_000

CERTIFICATE_HINT = """
Important: run certbot next (README.md, step 4). Until then there is no encryption, and
everybody on the way could read your secret key. Don't connect an AI before that."""


def main(arguments: list[str]) -> int:
    """Run a command and return the exit code."""
    try:
        if not arguments:
            _run_server()
        elif arguments == ["check"]:
            _check()
        elif arguments == ["permissions"]:
            _print_permissions()
        elif len(arguments) == 2 and arguments[0] == "webserver":
            _print_webserver_config(arguments[1])
        else:
            print(USAGE)
            return 2
    except UserFacingError as error:
        print(error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        pass
    return 0


def _run_server() -> None:
    """Answer requests from the AI."""
    # While the program loads, there is nothing to clean up. Afterwards, Python doesn't
    # have to look through it again each time it cleans up
    gc.disable()
    # Each command only loads what it needs
    from hacknplan_mcp.application import Application
    from hacknplan_mcp.http_server import serve

    application = Application(CONFIG_FILE)
    gc.freeze()
    gc.set_threshold(OBJECTS_BETWEEN_CLEANUPS)
    gc.enable()
    serve(application)


def _print_webserver_config(webserver: str) -> None:
    """Print the web server settings that belong to config.ini."""
    from hacknplan_mcp.webserver_config import create_webserver_config

    print(create_webserver_config(Settings(CONFIG_FILE), webserver))
    if webserver != "caddy":  # Caddy gets its certificate by itself
        # Not part of the settings, so it goes to the screen and not into the file
        print(CERTIFICATE_HINT, file=sys.stderr)


def _print_permissions() -> None:
    """Print the current permissions the way config.ini has them since 1.8.0."""
    from hacknplan_mcp.permission_text import permission_text

    settings = Settings(CONFIG_FILE)
    print(permission_text(settings.permissions))
    choice = "yes" if settings.removes_new_items else "no"
    # Not part of these sections, so it goes to the screen and not into a file
    print(f"\nIn [undo], use: remove_new_items = {choice}", file=sys.stderr)


def _check() -> None:
    """Test config.ini and the connection to Hack'n'Plan. This changes nothing."""
    from hacknplan_mcp.context import Context

    settings = Settings(CONFIG_FILE)
    print("config.ini      ok")
    context = Context(settings)
    user = context.api.get("/users/me")
    print(f"Hack'n'Plan     ok, signed in as {user['username']}")

    projects = context.projects()
    names = [f"{project.name} (id {project.id})" for project in projects]
    print(f"Projects        {', '.join(names) or 'none'}")
    for name in filter(None, [*settings.projects, settings.default_project]):
        context.find_project(name)  # complains if there is no such project
    if not projects:
        raise SettingsError(
            "The key works, but there is no project the AI may use. "
            "Check 'projects' in config.ini."
        )

    print("The AI may")
    groups: dict[str, list[str]] = {}
    for area, level in settings.permissions.items():
        group, _, name = area.partition(".")
        groups.setdefault(group, []).append(f"{name}: {level}")
    for group, levels in groups.items():
        print(f"  {group:<14}{', '.join(levels)}")
    _print_hints(settings)
    print("Everything is fine.")


def _print_hints(settings: Settings) -> None:
    """Mention what is optional and missing."""
    import importlib.util
    import shutil

    if settings.has_old_permissions:
        print(
            "Permissions     Your config.ini still has the section [permissions] from"
        )
        print(
            "                before 1.8.0. It works, but the new groups let you choose"
        )
        print("                more precisely. See 'Updating' in README.md.")
    missing = settings.missing_settings()
    if missing:
        print(f"New settings    {', '.join(missing)}")
        print("                They aren't in your config.ini yet, so careful defaults")
        print("                apply. README.md explains them under 'Updating'.")
    areas = ("tasks.attachments", "design_model.attachments")
    if not any(map(settings.can_read, areas)):
        return
    if importlib.util.find_spec("PIL") is None:
        print("Optional        sudo apt install python3-pil     to open large images")
    if shutil.which("pdftotext") is None:
        print("Optional        sudo apt install poppler-utils   to open PDF files")
