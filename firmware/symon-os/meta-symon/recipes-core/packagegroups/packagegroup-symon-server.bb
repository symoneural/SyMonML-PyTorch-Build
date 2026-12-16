SUMMARY = "Symon_Server packagegroup: API boundary, accounts, billing, and storage"
DESCRIPTION = "Installs the stateful control-plane services for Symon_Server. \
Talks to Symon_Engine over a configurable URL (localhost today, dedicated GPU rack later)."
LICENSE = "MIT"

inherit packagegroup

RDEPENDS:${PN} = "\
    symon-server \
    ca-certificates \
    sqlite3 \
"
