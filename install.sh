#!/bin/bash
#
# Installs the Hack'n'Plan server for AI assistants. You can run it again at any time:
# after an update, or to test everything. Your config.ini is never overwritten.
#
#   sudo bash install.sh                install, update or test
#   sudo bash install.sh --no-sandbox   if your vServer doesn't support the systemd sandbox
#   sudo bash install.sh --remove       remove the server (keeps your settings)
#
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

NAME=hacknplan-mcp
FOLDER=/opt/$NAME
CONFIG=$FOLDER/config.ini
UNITS=/etc/systemd/system

fail() { echo "Stopped: $*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || fail "please use sudo:  sudo bash install.sh"
[ -d /run/systemd/system ] || fail "this Linux runs without systemd. Start the server yourself instead: python3 server.py"
PYTHON=$(command -v python3) || fail "Python 3 is missing. On Debian and Ubuntu:  sudo apt install python3"
"$PYTHON" -c 'import sys, ssl; sys.exit(sys.version_info < (3, 8))' || fail "Python 3.8 or newer is needed, with ssl"

if [ "${1:-}" = --remove ]; then
    systemctl disable --now $NAME.socket $NAME.service 2>/dev/null || true
    rm -f $UNITS/$NAME.socket $UNITS/$NAME.service
    systemctl daemon-reload
    echo "The server is removed. To delete your settings and the undo log as well:"
    echo "  sudo rm -r $FOLDER /var/lib/$NAME; sudo userdel $NAME"
    exit 0
fi

# ---- a user of its own, without any rights ---------------------------------

id $NAME >/dev/null 2>&1 ||
    useradd --system --no-create-home --home-dir /nonexistent --shell "$(command -v nologin || echo /bin/false)" $NAME

# ---- files -----------------------------------------------------------------

install -d -m 755 $FOLDER
if [ "$PWD" != $FOLDER ]; then
    install -m 644 server.py install.sh README.md CHANGELOG.md $FOLDER/
    rm -rf $FOLDER/hacknplan_mcp $FOLDER/__pycache__   # leave nothing of an older version
    cp -r hacknplan_mcp $FOLDER/
    chown -R root:root $FOLDER/hacknplan_mcp
    chmod -R u=rwX,go=rX $FOLDER/hacknplan_mcp
    [ -e $CONFIG ] || install -m 600 config.ini $CONFIG
fi

# Create the secret key for the AI if there is none yet
"$PYTHON" - $CONFIG <<'EOF'
import re, secrets, sys
with open(sys.argv[1], encoding="utf-8-sig") as file:
    text = file.read()
new = re.sub(r"(?m)^secret_key[ \t]*=[ \t]*$", "secret_key = " + secrets.token_urlsafe(32), text)
if new != text:
    with open(sys.argv[1], "w", encoding="utf-8") as file:
        file.write(new)
EOF

chown root:$NAME $CONFIG   # only root can change the settings,
chmod 640 $CONFIG          # only root and the server can read them

# Translate the program once, which saves time and memory at every start
"$PYTHON" -I -m compileall -q $FOLDER/hacknplan_mcp

# ---- packages that open more attachments -----------------------------------

# python3-pil is for large and unusual images, poppler-utils for PDF files. Both are
# optional, so the server gets installed even if this doesn't work
PACKAGES=()
# Not needed if every line about attachments says "off"
if ! grep -q '^attachments[[:space:]]*=' $CONFIG ||
    grep -Eq '^attachments[[:space:]]*=[[:space:]]*(read|write)' $CONFIG; then
    "$PYTHON" -c 'import PIL' 2>/dev/null || PACKAGES+=(python3-pil)
    command -v pdftotext >/dev/null || PACKAGES+=(poppler-utils)
fi
if [ ${#PACKAGES[@]} -gt 0 ] && command -v apt-get >/dev/null; then
    echo "Installing ${PACKAGES[*]} to open images and PDF files. This can take a minute."
    # Nobody has to answer questions, and none of your other programs is restarted
    export DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1
    apt-get -qq update || true
    apt-get -qq install --no-install-recommends "${PACKAGES[@]}" >/dev/null ||
        echo "That didn't work. The server runs without them, only some attachments can't be opened."
fi

# ---- systemd: opens the port, wakes the server up and locks it in ----------

PORT=$(sed -n 's/^port[ \t]*=[ \t]*\([0-9][0-9]*\).*/\1/p' $CONFIG)

SANDBOX="
# It can read the system and write its undo log, nothing else
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictNamespaces=yes
RestrictSUIDSGID=yes
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
LockPersonality=yes
MemoryDenyWriteExecute=yes
SystemCallArchitectures=native
SystemCallFilter=@system-service"
[ "${1:-}" != --no-sandbox ] || SANDBOX=""

cat > $UNITS/$NAME.socket <<EOF
# Created by $FOLDER/install.sh
[Unit]
Description=Hack'n'Plan server for AI assistants (wakes up when needed)

[Socket]
ListenStream=127.0.0.1:${PORT:-8765}

[Install]
WantedBy=sockets.target
EOF

cat > $UNITS/$NAME.service <<EOF
# Created by $FOLDER/install.sh
[Unit]
Description=Hack'n'Plan server for AI assistants
Requires=$NAME.socket
After=network-online.target
StartLimitIntervalSec=60
StartLimitBurst=20

[Service]
ExecStart=$PYTHON -E -s -S $FOLDER/server.py
User=$NAME
StateDirectory=$NAME
StateDirectoryMode=0700
UMask=0077

# It can never slow down the rest of your machine: other programs go first (Nice), and
# it uses one CPU core at most. It normally needs 13 to 25 MB.
# Only opening large attachments takes more, and only for a short time
MemoryMax=250M
CPUQuota=100%
TasksMax=8
Nice=10
# After a large attachment, give the memory back to Linux right away
Environment=MALLOC_TRIM_THRESHOLD_=131072

NoNewPrivileges=yes
CapabilityBoundingSet=$SANDBOX
EOF

systemctl daemon-reload
systemctl stop $NAME.socket $NAME.service 2>/dev/null || true
systemctl reset-failed $NAME.socket $NAME.service 2>/dev/null || true
systemctl enable --quiet $NAME.socket
systemctl start $NAME.socket

# ---- test ------------------------------------------------------------------

echo "Installed in $FOLDER"
echo
if ! runuser -u $NAME -- "$PYTHON" -E -s $FOLDER/server.py check; then
    echo
    echo "Next: fix this in the config file, then run this script again."
    echo "  sudo nano $CONFIG"
    echo "  sudo bash $FOLDER/install.sh"
    exit 1
fi

# Knock on the door once, the way your web server will do it
if "$PYTHON" - $CONFIG <<'EOF'
import configparser, json, sys, urllib.request
config = configparser.ConfigParser(interpolation=None)
config.read(sys.argv[1], encoding="utf-8-sig")
# Before 1.5.0, the section [access] was called [claude]
secret_key = config.get("access", "secret_key", fallback="") or config.get("claude", "secret_key", fallback="")
request = urllib.request.Request(
    f"http://127.0.0.1:{config.get('server', 'port', fallback='8765')}/mcp",
    json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode(),
    {"Authorization": "Bearer " + secret_key},
)
try:
    urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=30).read()
except OSError as error:
    sys.exit(f"The server didn't answer: {error}")
EOF
then
    echo "The server wakes up and answers. Next: step 4 in $FOLDER/README.md"
    echo "Only connect an AI through https://. Without a certificate, others could read your secret key."
else
    journalctl -u $NAME -n 8 --no-pager 2>/dev/null || true
    fail "the server doesn't start. If the lines above say NAMESPACE or SECCOMP, run:  sudo bash $FOLDER/install.sh --no-sandbox"
fi
