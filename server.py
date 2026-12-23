#!/usr/bin/env python3
"""Starts the Hack'n'Plan server for Claude.

All settings are in config.ini. "python3 server.py help" lists the commands.
"""

import sys

from hacknplan_mcp.cli import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
