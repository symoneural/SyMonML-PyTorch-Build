"""symon-trade: a handshake-verified Kalshi MCP client/server.

Client side  -> talks to the Kalshi Trade API (REST), with a contract/handshake
                layer that pins each endpoint's shape and fails loud on drift.
Server side  -> `symon-trade`, the MCP server Symon / Symon Studio connects to.

See README.md for the full architecture and the beta-endpoint tracking workflow.
"""

__version__ = "0.1.0"
