"""Reads config.ini and checks every value before the server uses it."""

from __future__ import annotations

import configparser
import os
import re

from hacknplan_mcp.errors import InvalidInputError, SettingsError

BASE_FOLDER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_FILE = os.environ.get(
    "HACKNPLAN_MCP_CONFIG", os.path.join(BASE_FOLDER, "config.ini")
)

DEFAULT_API_URL = "https://api.hacknplan.com/v0"
DEFAULT_PORT = 8765
DEFAULT_QUIET_MINUTES = 5  # as long as names are remembered, see cache.py
MIN_SECRET_KEY_LENGTH = 24
ZONEINFO_FOLDER = "/usr/share/zoneinfo"

# The areas in [permissions] and the values that each of them accepts
PERMISSION_LEVELS = {
    "tasks": ("off", "read", "write"),
    "boards": ("off", "read", "write"),
    "milestones": ("off", "read", "write"),
    "design_model": ("off", "read", "write"),
    "members": ("read", "write"),
    "attachments": ("off", "read", "write"),
    "project_settings": ("read", "write"),
    "roles": ("read", "write"),
    "new_projects": ("off", "write"),
}
DELETE_MODES = ("no", "undo", "yes")

KNOWN_SETTINGS = {
    "hacknplan": ("api_key", "api_url", "projects", "default_project"),
    "access": ("secret_key",),
    "permissions": (*PERMISSION_LEVELS, "delete"),
    "undo": ("keep",),
    "attachments": ("largest_image_kb",),
    "server": ("domain", "port", "allowed_ips", "sleep_after_minutes", "timezone"),
}
# Sections that had another name before 1.5.0. The old name still works
OLD_SECTION_NAMES = {"access": "claude"}


class Settings:
    """All settings from config.ini, checked and converted."""

    def __init__(self, path: str) -> None:
        """Read the file and stop with a clear message at the first mistake."""
        self._parser = _read_config_file(path)
        self._reject_unknown_settings()

        self.domain = self._text("server", "domain").lower()
        self.port = self._number("server", "port", DEFAULT_PORT, 1024, 65535)
        self.allowed_ips = self._list("server", "allowed_ips")
        self.sleep_after_minutes = self._number(
            "server", "sleep_after_minutes", DEFAULT_QUIET_MINUTES, 0, 1440
        )
        self.timezone = self._checked_timezone()

        # If a line is missing, the careful choice applies: only reading, no deleting
        self.permissions = {
            area: self._choice(
                "permissions", area, "read" if "read" in levels else "off", levels
            )
            for area, levels in PERMISSION_LEVELS.items()
        }
        self.delete_mode = self._choice("permissions", "delete", "no", DELETE_MODES)
        self.remembered_changes = self._number("undo", "keep", 200, 1, 10000)
        self.largest_image_kb = self._number(
            "attachments", "largest_image_kb", 700, 20, 5000
        )

        self.projects = self._list("hacknplan", "projects")
        self.default_project = self._text("hacknplan", "default_project")
        self.api_url = self._checked_api_url()
        self.secret_key = self._checked_secret_key()
        self.api_key = self._checked_api_key()

    def can_read(self, area: str) -> bool:
        """Return whether the AI may see this area at all."""
        return self.permissions[area] != "off"

    def can_write(self, area: str) -> bool:
        """Return whether the AI may change something in this area."""
        return self.permissions[area] == "write"

    def require_read(self, area: str) -> None:
        """Stop if the AI may not see this area."""
        if not self.can_read(area):
            name = area.replace("_", " ")
            raise InvalidInputError(f"config.ini doesn't let the AI see: {name}.")

    def require_write(self, area: str) -> None:
        """Stop if the AI may not change anything in this area."""
        if not self.can_write(area):
            name = area.replace("_", " ")
            raise InvalidInputError(f"config.ini doesn't let the AI change: {name}.")

    def missing_settings(self) -> list[str]:
        """List what config.ini doesn't mention yet, for example after an update."""
        return [
            f"[{section}] {name}"
            for section, names in KNOWN_SETTINGS.items()
            for name in names
            if not self._parser.has_option(section, name)
            and not self._parser.has_option(OLD_SECTION_NAMES.get(section, ""), name)
        ]

    # Converting single values

    def _text(self, section: str, name: str, default: str = "") -> str:
        """Return a value as text. An empty value counts as missing."""
        value = self._parser.get(section, name, fallback="").strip()
        if not value and section in OLD_SECTION_NAMES:
            value = self._parser.get(OLD_SECTION_NAMES[section], name, fallback="")
        return value.strip() or default

    def _list(self, section: str, name: str) -> list[str]:
        """Return the parts of a comma-separated value."""
        parts = self._text(section, name).split(",")
        return [part.strip() for part in parts if part.strip()]

    def _number(
        self, section: str, name: str, default: int, lowest: int, highest: int
    ) -> int:
        """Return a whole number and make sure that it is within the limits."""
        text = self._text(section, name, str(default))
        if not text.isdigit() or not lowest <= int(text) <= highest:
            raise SettingsError(
                f"config.ini: {name} must be a number from {lowest} to {highest}, "
                f"not '{text}'."
            )
        return int(text)

    def _choice(
        self, section: str, name: str, default: str, choices: tuple[str, ...]
    ) -> str:
        """Return one of several allowed words."""
        text = self._text(section, name, default).lower()
        if text not in choices:
            raise SettingsError(
                f"config.ini: {name} must be one of {', '.join(choices)}, not '{text}'."
            )
        return text

    # Values with rules of their own

    def _reject_unknown_settings(self) -> None:
        """Report typos. Ignoring them could leave a protection switched off."""
        known_settings = dict(KNOWN_SETTINGS)
        for section, old_name in OLD_SECTION_NAMES.items():
            known_settings[old_name] = KNOWN_SETTINGS[section]
        for section in self._parser.sections():
            for name in self._parser[section]:
                if name not in known_settings.get(section, ()):
                    raise SettingsError(
                        f"config.ini: unknown setting '{name}' in [{section}]. "
                        "Is it a typo?"
                    )

    def _checked_timezone(self) -> str:
        """Return the time zone. Linux would silently use UTC for an unknown one."""
        timezone = self._text("server", "timezone", "UTC")
        looks_valid = re.fullmatch(r"[A-Za-z0-9_+-][A-Za-z0-9_+/-]*", timezone)
        can_be_looked_up = os.path.isdir(ZONEINFO_FOLDER)
        exists = os.path.isfile(os.path.join(ZONEINFO_FOLDER, timezone))
        if not looks_valid or (can_be_looked_up and not exists):
            raise SettingsError(
                f"config.ini: unknown timezone '{timezone}'. Example: Europe/Berlin"
            )
        return timezone

    def _checked_api_url(self) -> str:
        """Return the address of the API. The key must never travel unencrypted."""
        api_url = self._text("hacknplan", "api_url", DEFAULT_API_URL).rstrip("/")
        local_test = r"http://(127\.0\.0\.1|localhost)(:\d+)?/"
        if not api_url.startswith("https://") and not re.match(local_test, api_url):
            raise SettingsError("config.ini: api_url must start with https://")
        return api_url

    def _checked_secret_key(self) -> str:
        """Return the key that lets the AI in. It must be hard to guess."""
        secret_key = self._text("access", "secret_key")
        if len(secret_key) < MIN_SECRET_KEY_LENGTH:
            raise SettingsError(
                "config.ini: secret_key is empty or too short. "
                "install.sh creates a good one."
            )
        return secret_key

    def _checked_api_key(self) -> str:
        """Return the key for Hack'n'Plan."""
        api_key = self._text("hacknplan", "api_key")
        if not api_key:
            raise SettingsError(
                "config.ini: api_key is empty. Create one in Hack'n'Plan: "
                "your picture > Settings > API."
            )
        return api_key


def _read_config_file(path: str) -> configparser.ConfigParser:
    """Parse the file. Errors never repeat a line, because it could contain a key."""
    parser = configparser.ConfigParser(interpolation=None)
    try:
        with open(path, encoding="utf-8-sig") as config_file:
            parser.read_file(config_file)
    except (OSError, UnicodeError) as error:
        raise SettingsError(f"config.ini can't be opened: {error}") from error
    except configparser.Error as error:
        # Depending on the mistake, Python stores the line number in different places
        errors = getattr(error, "errors", None) or [("?", "")]
        line_number = getattr(error, "lineno", None) or errors[0][0]
        raise SettingsError(
            f"config.ini has a mistake in or near line {line_number}."
        ) from None
    return parser
