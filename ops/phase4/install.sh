#!/usr/bin/env bash
# Install or update the copy of the factory that runs unattended, and start it.
#
#   bash ops/phase4/install.sh [REF]        REF defaults to origin/main
#
# Run it inside WSL as the user the factory runs as. It keeps a clone of this
# repository at ~/.local/share/software-factory/app, checked out at REF, with its own
# virtual environment, and a systemd user service that starts the daemon at boot and
# starts it again if it stops. A second service serves the status page. The daemon never
# updates this copy itself: what runs with the factory's credentials changes only when the
# owner runs this script.
set -euo pipefail

REF="${1:-origin/main}"
URL="${FACTORY_REPO_URL:-https://github.com/Hybrinter/software-factory.git}"
HOME_DIR="$HOME/.local/share/software-factory"
APP="$HOME_DIR/app"
VENV="$HOME_DIR/venv"
UNIT_DIR="$HOME/.config/systemd/user"
UNIT="factory-daemon.service"
PAGE_UNIT="factory-page.service"
PAGE_PORT="${FACTORY_PAGE_PORT:-4180}"
export PATH="$HOME/.local/bin:$PATH"
# The versions the factory was last tried on. Both tools update themselves when somebody
# runs them by hand, so the daemon uses its own copies. To move to a newer one, try it,
# change the number here, and run this script again.
CLAUDE_VERSION=2.1.348
AGY_VERSION=1.6.1

for tool in git uv podman systemctl; do
    command -v "$tool" >/dev/null || { echo "$tool is not installed"; exit 1; }
done
for file in apps/agent.json apps/gate.json secrets/claude-oauth-token; do
    [ -e "$HOME/.config/software-factory/$file" ] \
        || { echo "missing ~/.config/software-factory/$file (see ops/phase0/README.md)"; exit 1; }
done

mkdir -p "$HOME_DIR/tools" "$UNIT_DIR"
pin() {  # keep a copy of tool $1 at version $2, taken from the one installed for this user
    local kept="$HOME_DIR/tools/$1-$2" have
    [ -x "$kept" ] && return
    command -v "$1" >/dev/null || { echo "$1 is not installed"; exit 1; }
    have="$(DISABLE_AUTOUPDATER=1 AGY_CLI_DISABLE_AUTO_UPDATE=true "$1" --version \
        | grep -oE '[0-9]+(\.[0-9]+)+' | head -1)"
    [ "$have" = "$2" ] || { echo "$1 is at ${have:-an unknown version} and the factory was" \
        "tried on $2. Install $2, or try $have and change its number in this script."; exit 1; }
    cp --reflink=auto "$(readlink -f "$(command -v "$1")")" "$kept.new"
    chmod 755 "$kept.new"
    mv "$kept.new" "$kept"
    echo "Kept a copy of $1 $2 for the daemon."
}
pin claude "$CLAUDE_VERSION"
pin agy "$AGY_VERSION"

old=""
if [ -d "$APP/.git" ]; then
    old="$(git -C "$APP" rev-parse --quiet --verify HEAD || true)"
else
    git clone --quiet "$URL" "$APP"
fi
git -C "$APP" fetch --quiet --prune origin
new="$(git -C "$APP" rev-parse --verify "$REF^{commit}")"

if [ -n "$old" ] && [ "$old" != "$new" ]; then
    echo "Updating the running copy from ${old:0:10} to ${new:0:10}. What changes:"
    git -C "$APP" log --oneline --no-decorate "$old..$new" | sed 's/^/  /' | head -40
    git -C "$APP" diff --stat "$old" "$new" -- src factory.yaml pyproject.toml uv.lock | tail -25
fi
git -C "$APP" checkout --quiet --detach "$new"
UV_PROJECT_ENVIRONMENT="$VENV" uv sync --quiet --frozen --no-dev --project "$APP"

cat > "$UNIT_DIR/$UNIT" <<UNIT_FILE
[Unit]
Description=Software factory daemon
Documentation=https://github.com/Hybrinter/software-factory
After=network-online.target
StartLimitIntervalSec=0

[Service]
Type=simple
WorkingDirectory=$APP
Environment=PATH=$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin
Environment=FACTORY_CONFIG=$APP/factory.yaml
Environment=FACTORY_CLAUDE_BIN=$HOME_DIR/tools/claude-$CLAUDE_VERSION
Environment=FACTORY_AGY_BIN=$HOME_DIR/tools/agy-$AGY_VERSION
Environment=FACTORY_REVISION=${new:0:12}
Environment=PYTHONUNBUFFERED=1
ExecStart=$VENV/bin/factory daemon run
# Whatever stops it, it starts again and picks up where GitHub and its records say it was.
Restart=always
RestartSec=20
# A stop takes the gate and any agent client with it; containers they started are
# cleared by the next start.
KillMode=control-group
TimeoutStopSec=30
# A proxy's container does not end on the stop signal and would hold the stop up for the
# whole timeout. The next start makes new ones.
ExecStopPost=-/bin/sh -c 'podman ps -aq --filter label=factory.proxy | xargs -r podman rm -f -t 0'

[Install]
WantedBy=default.target
UNIT_FILE

# A service of its own, so that the page still answers when the daemon does not.
cat > "$UNIT_DIR/$PAGE_UNIT" <<UNIT_FILE
[Unit]
Description=Software factory status page
Documentation=https://github.com/Hybrinter/software-factory
StartLimitIntervalSec=0

[Service]
Type=simple
WorkingDirectory=$APP
Environment=FACTORY_CONFIG=$APP/factory.yaml
Environment=PYTHONUNBUFFERED=1
ExecStart=$VENV/bin/factory page --port $PAGE_PORT
Restart=always
RestartSec=20

[Install]
WantedBy=default.target
UNIT_FILE

systemctl --user daemon-reload
systemctl --user enable --quiet "$UNIT" "$PAGE_UNIT"
systemctl --user restart "$UNIT" "$PAGE_UNIT"
loginctl show-user "$USER" --property=Linger | grep -q yes \
    || echo "Warning: linger is off, so the daemon stops when you log out. Run: loginctl enable-linger $USER"
sleep 3
systemctl --user --no-pager --lines=0 status "$UNIT" | sed -n '1,5p'
echo
echo "Installed ${new:0:10}. The daemon's log: journalctl --user -u $UNIT -f"
echo "What it is doing:  http://localhost:$PAGE_PORT"
echo "The same in text:  $VENV/bin/factory daemon status   (from $APP)"
echo "To stop it:        systemctl --user disable --now $UNIT $PAGE_UNIT"
