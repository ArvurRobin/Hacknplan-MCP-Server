"""Reads config.ini files and creates the settings for the web server from them."""

from __future__ import annotations

import os
import tempfile
import unittest
import unittest.mock

from hacknplan_mcp.errors import SettingsError
from hacknplan_mcp.http_server import _refuse
from hacknplan_mcp.settings import Settings
from hacknplan_mcp.webserver_config import TEMPLATES, create_webserver_config

SECRET_KEY = "only-for-tests-" + "x" * 20
CONFIG = """\
[hacknplan]
api_key = test
[{section}]
secret_key = {secret_key}
[server]
domain = mcp.test.de
allowed_ips = {allowed_ips}
"""


class SettingsTest(unittest.TestCase):
    """Prepares a config.ini for every test."""

    def read(self, section="access", allowed_ips="all", more="") -> Settings:
        """Write a config.ini and read it."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = os.path.join(folder.name, "config.ini")
        text = CONFIG.format(
            section=section, secret_key=SECRET_KEY, allowed_ips=allowed_ips
        )
        with open(path, "w", encoding="utf-8") as file:
            file.write(text + more)
        return Settings(path)


class SectionNameTest(SettingsTest):
    """The section [access] was called [claude] before 1.5.0."""

    def test_both_names_work(self):
        for section in ("access", "claude"):
            with self.subTest(section):
                settings = self.read(section)
                self.assertEqual(settings.secret_key, SECRET_KEY)
                self.assertNotIn("[access] secret_key", settings.missing_settings())

    def test_new_name_wins(self):
        more = "[claude]\nsecret_key = " + "y" * 30
        self.assertEqual(self.read(more=more).secret_key, SECRET_KEY)

    def test_typos_are_still_found(self):
        with self.assertRaises(SettingsError):
            self.read("acess")
        with self.assertRaises(SettingsError):
            self.read(more="[claude]\nsecret_kei = 1")


class TimezoneTest(SettingsTest):
    """Linux only has time zones in one folder."""

    def test_only_time_zones(self):
        for timezone in ("Europe/Berlin", "UTC", "Etc/GMT+1"):
            with self.subTest(timezone):
                settings = self.read(more=f"timezone = {timezone}")
                self.assertEqual(settings.timezone, timezone)
        for timezone in ("/etc/passwd", "../../../etc/passwd", "Europe/Nowhere"):
            with self.subTest(timezone), self.assertRaises(SettingsError):
                self.read(more=f"timezone = {timezone}")


class WebserverTest(SettingsTest):
    """Who gets through to the server."""

    def test_everybody(self):
        for webserver in TEMPLATES:
            with self.subTest(webserver):
                text = create_webserver_config(self.read(), webserver)
                for word in ("deny all", "Require ip", "remote_ip"):
                    self.assertNotIn(word, text)

    def test_certain_addresses(self):
        rules = {
            "nginx": "allow 192.0.2.1/32;\n        deny all;",
            "apache": "Require ip 10.0.0.0/8 192.0.2.1/32",
            "caddy": "remote_ip 10.0.0.0/8 192.0.2.1/32",
        }
        settings = self.read(allowed_ips="10.0.0.0/8, 192.0.2.1")
        for webserver, rule in rules.items():
            with self.subTest(webserver):
                self.assertIn(rule, create_webserver_config(settings, webserver))

    def test_mistakes_never_open_the_server(self):
        for allowed_ips in ("", "al", "all, 10.0.0.0/8"):
            with self.subTest(allowed_ips), self.assertRaises(SettingsError):
                settings = self.read(allowed_ips=allowed_ips)
                create_webserver_config(settings, "nginx")


class OriginTest(SettingsTest):
    """Browsers say which website a request comes from."""

    def status(self, origin: str, key: str = SECRET_KEY) -> int | None:
        """Return the status of a refusal, or None if the request is welcome."""
        application = unittest.mock.Mock(settings=self.read())
        headers = {"origin": origin, "authorization": f"Bearer {key}"}
        reply = _refuse(application, "POST", "/mcp", headers)
        return reply.status if reply else None

    def test_every_ai_is_welcome_with_the_key(self):
        origins = ("", "https://claude.ai", "https://chatgpt.com", "vscode-file://app")
        for origin in (*origins, "http://localhost:6274", "http://127.0.0.1"):
            with self.subTest(origin):
                self.assertIsNone(self.status(origin))
                self.assertEqual(self.status(origin, key="wrong"), 401)

    def test_websites_without_encryption_are_refused(self):
        for origin in ("http://example.com", "http://localhost.example.com"):
            with self.subTest(origin):
                self.assertEqual(self.status(origin), 403)


if __name__ == "__main__":
    unittest.main()
