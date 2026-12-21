#!/bin/sh
# Start the call translator automatically on this Mac.
#
#   speech/install_translator.sh            start now and at every login
#   speech/install_translator.sh uninstall  stop it and remove it
#
# Only a small program stays running; it loads the models when someone
# presses Call and unloads them a few minutes after the call (see
# speech/worker.py).
#
# macOS does not let background programs read the Desktop and Documents
# folders, so the translator runs from ~/Library/Application Support:
# speech/.venv and speech/models are moved there (links are left here,
# so everything else works as before) and the code and worker.env are
# copied there. Run this again after changing worker.py or engine.py.
#
# While it runs, the Mac does not go to sleep on its own when it is
# plugged in (the screen still turns off), so calls can reach it.
# Output goes to ~/Library/Logs/twohobby-translator.log.

set -e

LABEL="com.twohobby.translator"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/twohobby-translator.log"
HERE="$(cd "$(dirname "$0")" && pwd)"
HOME_DIR="$HOME/Library/Application Support/TwoHobby Translator"
PYTHON="$HOME_DIR/.venv/bin/python"
DOMAIN="gui/$(id -u)"

launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true

if [ "$1" = "uninstall" ]; then
    rm -f "$PLIST"
    echo "The translator is stopped and will not start at login."
    exit 0
fi

if [ ! -f "$HERE/worker.env" ]; then
    echo "Create speech/worker.env first (see speech/README.md)." >&2
    exit 1
fi

mkdir -p "$HOME_DIR" "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"

for folder in .venv models; do
    if [ -d "$HERE/$folder" ] && [ ! -L "$HERE/$folder" ]; then
        if [ -e "$HOME_DIR/$folder" ]; then
            echo "$HOME_DIR/$folder already exists; move it away first." >&2
            exit 1
        fi
        mv "$HERE/$folder" "$HOME_DIR/$folder"
        ln -s "$HOME_DIR/$folder" "$HERE/$folder"
    fi
done

if [ ! -x "$PYTHON" ]; then
    echo "Set up speech/.venv first (see speech/README.md)." >&2
    exit 1
fi

cp "$HERE/worker.py" "$HERE/engine.py" "$HOME_DIR/"
cp "$HERE/worker.env" "$HOME_DIR/worker.env"
chmod 600 "$HOME_DIR/worker.env"

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$LABEL</string>
    <key>ProgramArguments</key>
    <array>
        <string>/usr/bin/caffeinate</string>
        <string>-s</string>
        <string>$PYTHON</string>
        <string>$HOME_DIR/worker.py</string>
    </array>
    <key>WorkingDirectory</key>
    <string>$HOME_DIR</string>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PYTHONUNBUFFERED</key>
        <string>1</string>
    </dict>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>ThrottleInterval</key>
    <integer>10</integer>
    <key>StandardOutPath</key>
    <string>$LOG</string>
    <key>StandardErrorPath</key>
    <string>$LOG</string>
</dict>
</plist>
EOF

launchctl bootstrap "$DOMAIN" "$PLIST"
echo "The translator is running and will start at every login."
echo "Log: $LOG"
