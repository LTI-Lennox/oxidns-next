#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
set -eu
if [ "${1:-}" = mcp ]; then
    shift
    export OXIDNS_MCP_TRANSPORT="${OXIDNS_MCP_TRANSPORT:-streamable_http}"
    export OXIDNS_MCP_HOST="${OXIDNS_MCP_HOST:-0.0.0.0}"
    export OXIDNS_DNS_PORT="${OXIDNS_DNS_PORT:-53}"
    export OXIDNS_MCP_SETTINGS="${OXIDNS_MCP_SETTINGS:-/etc/oxidns-next/data/mcp.json}"
    exec /opt/oxidns-mcp/.venv/bin/python /opt/oxidns-mcp/server.py "$@"
fi
exec /usr/local/bin/oxidns-next "$@"
