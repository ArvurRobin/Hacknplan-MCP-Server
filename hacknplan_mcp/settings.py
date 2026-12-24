"""Reads config.ini and checks every value before the server uses it."""

from __future__ import annotations

import configparser
import os
import re

from hacknplan_mcp.errors import InvalidInputError, SettingsError
from hacknplan_mcp.permissions import (
    AREAS,
    OLD_DELETE_MODES,
    OLD_LEVELS,
    careful_level,
    translate_old_levels,
)

BASE_FOLDER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_FILE = os.environ.get(
    "HACKNPLAN_MCP_CONFIG", os.path.join(BASE_FOLDER, "config.ini")
)

DEFAULT_API_URL = "https://api.hacknplan.com/v0"
DEFAULT_PORT = 8765
DEFAULT_QUIET_MINUTES = 5  # as long as names are remembered, see cache.py
MIN_SECRET_KEY_LENGTH = 24
ZONEINFO_FOLDER = "/usr/share/zoneinfo"

KNOWN_SETTINGS = {
    "hacknplan": ("api_key", "api_url", "projects", "default_project"),
    "access": ("secret_key",),
    "undo": ("keep", "remove_new_items"),
    "attachments": ("largest_image_kb",),
    "server": ("domain", "port", "allowed_ips", "sleep_after_minutes", "timezone"),
}
# The permissions have a section for each group, for example [permissions.tasks]
for _area in AREAS:
    _group, _, _name = _area.partition(".")
    _section = f"permissions.{_group}"
    KNOWN_SETTINGS[_section] = (*KNOWN_SETTINGS.get(_section, ()), _name)

# Before 1.8.0, there was only one section for all permissions. It still works
OLD_PERMISSIONS = "permissions"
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

        self.has_old_permissions = self._parser.has_section(OLD_PERMISSIONS)
        self.permissions = self._read_permissions()
        # May undo_change delete what this server has created itself?
        self.removes_new_items = self._may_remove_new_items()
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
        return self.permissions[area] in ("write", "delete")

    def can_delete(self, area: str) -> bool:
        """Return whether the AI may delete something in this area."""
        return self.permissions[area] == "delete"

    def require_read(self, area: str) -> None:
        """Stop if the AI may not see this area."""
        if not self.can_read(area):
            raise _refusal("see", area)

    def require_write(self, area: str) -> None:
        """Stop if the AI may not change anything in this area."""
        if not self.can_write(area):
            raise _refusal("change", area)

    def require_delete(self, area: str) -> None:
        """Stop if the AI may not delete anything in this area."""
        if not self.can_delete(area):
            raise _refusal("delete", area)

    def missing_settings(self) -> list[str]:
        """List what config.ini doesn't mention yet, for example after an update."""
        return [
            f"[{section}] {name}"
            for section, names in KNOWN_SETTINGS.items()
            for name in names
            if not self._is_covered_by_old_permissions(section, name)
            if not self._parser.has_option(section, name)
            and not self._parser.has_option(OLD_SECTION_NAMES.get(section, ""), name)
        ]

    # Permissions

    def _read_permissions(self) -> dict[str, str]:
        """Return the level of every area.

        If a line is missing, the old section [permissions] decides. Without that one,
        the careful choice applies: only reading.
        """
        defaults = {area: careful_level(levels) for area, (levels, _) in AREAS.items()}
        if self.has_old_permissions:
            old = {
                name: self._choice(OLD_PERMISSIONS, name, careful_level(levels), levels)
                for name, levels in OLD_LEVELS.items()
            }
            defaults = translate_old_levels(old, self._old_delete_mode())
        permissions: dict[str, str] = {}
        for area, (levels, parent) in AREAS.items():
            group, _, name = area.partition(".")
            level = self._choice(f"permissions.{group}", name, defaults[area], levels)
            is_hidden = parent is not None and permissions[parent] == "off"
            permissions[area] = "off" if is_hidden else level
        return permissions

    def _is_covered_by_old_permissions(self, section: str, name: str) -> bool:
        """Return whether the old section decides if this setting is missing."""
        is_permission = section.startswith("permissions.") or name == "remove_new_items"
        return self.has_old_permissions and is_permission

    def _old_delete_mode(self) -> str:
        """Return the setting 'delete' of the old section [permissions]."""
        return self._choice(OLD_PERMISSIONS, "delete", "no", OLD_DELETE_MODES)

    def _may_remove_new_items(self) -> bool:
        """Return whether an undo may delete new items."""
        old_choice = "no" if self._old_delete_mode() == "no" else "yes"
        choice = self._choice("undo", "remove_new_items", old_choice, ("no", "yes"))
        return choice == "yes"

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
                f"config.ini: {name} in [{section}] must be one of "
                f"{', '.join(choices)}, not '{text}'."
            )
        return text

    # Values with rules of their own

    def _reject_unknown_settings(self) -> None:
        """Report typos. Ignoring them could leave a protection switched off."""
        known_settings = {**KNOWN_SETTINGS, OLD_PERMISSIONS: (*OLD_LEVELS, "delete")}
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


def _refusal(action: str, area: str) -> InvalidInputError:
    """Return the error for something that isn't allowed, and say where to change it."""
    group, _, name = area.partition(".")
    return InvalidInputError(
        f"config.ini doesn't let the AI {action} this: '{name}' in "
        f"[permissions.{group}]."
    )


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
