"""Creates the settings for the web server in front of this program."""

from __future__ import annotations

import ipaddress
import re

from hacknplan_mcp.errors import SettingsError
from hacknplan_mcp.settings import Settings

NGINX = """\
# Created from config.ini by: server.py webserver nginx
server {{
    listen 80;
    server_name {domain};

    location = /mcp {{
{rules}
        deny all;
        proxy_pass http://127.0.0.1:{port};
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_read_timeout 240s;
    }}
    location / {{
        return 404;
    }}
}}"""

APACHE = """\
# Created from config.ini by: server.py webserver apache
<VirtualHost *:80>
    ServerName {domain}
    <Location "/mcp">
        Require ip {addresses}
        ProxyPass "http://127.0.0.1:{port}/mcp" timeout=240
    </Location>
</VirtualHost>"""

CADDY = """\
# Created from config.ini by: server.py webserver caddy
{domain} {{
    @claude remote_ip {addresses}
    handle @claude {{
        reverse_proxy 127.0.0.1:{port}
    }}
    handle {{
        respond 403
    }}
}}"""

TEMPLATES = {"nginx": NGINX, "apache": APACHE, "caddy": CADDY}


def create_webserver_config(settings: Settings, webserver: str) -> str:
    """Fill in the template for nginx, apache or caddy."""
    if webserver not in TEMPLATES:
        raise SettingsError("Use nginx, apache or caddy.")
    is_valid_domain = re.fullmatch(r"([a-z0-9-]+\.)+[a-z0-9-]{2,}", settings.domain)
    if not is_valid_domain or settings.domain.endswith("example.com"):
        raise SettingsError(
            "Enter your own domain in config.ini first, for example: "
            "domain = mcp.your-domain.de"
        )
    if not settings.allowed_ips:
        raise SettingsError("config.ini: allowed_ips is empty, so nobody can get in.")
    try:
        networks = [str(ipaddress.ip_network(text)) for text in settings.allowed_ips]
    except ValueError as error:
        raise SettingsError(f"config.ini: allowed_ips: {error}") from None

    return TEMPLATES[webserver].format(
        domain=settings.domain,
        port=settings.port,
        addresses=" ".join(networks),
        rules="\n".join(f"        allow {network};" for network in networks),
    )
