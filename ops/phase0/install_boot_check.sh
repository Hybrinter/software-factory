#!/usr/bin/env bash
# Install (or with "remove", uninstall) the phase 0 boot check as a systemd user unit.
# Needs lingering for the user (`loginctl enable-linger`), so the unit runs at WSL boot
# with nobody logged in.
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
LIB="$HOME/.local/lib/software-factory"
UNIT_DIR="$HOME/.config/systemd/user"
UNIT="factory-boot-check.service"

if [ "${1:-install}" = "remove" ]; then
  systemctl --user disable "$UNIT" 2>/dev/null || true
  rm -f "$UNIT_DIR/$UNIT" "$LIB/boot-check.sh"
  systemctl --user daemon-reload
  echo "removed $UNIT"
  exit 0
fi

mkdir -p "$LIB" "$UNIT_DIR"
# Copy out of the Windows mount so the unit does not depend on it; drop any CRLF.
tr -d '\r' < "$HERE/boot_check.sh" > "$LIB/boot-check.sh"
chmod 700 "$LIB/boot-check.sh"
cat > "$UNIT_DIR/$UNIT" <<EOF
[Unit]
Description=Software factory phase 0: both model CLIs run headless after boot

[Service]
Type=oneshot
ExecStart=$LIB/boot-check.sh
TimeoutStartSec=600

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable "$UNIT"
echo "installed $UNIT (linger: $(loginctl show-user "$USER" -p Linger --value))"
