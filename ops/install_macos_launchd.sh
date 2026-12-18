#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON_BIN="$(command -v python3)"
LAUNCH_DIR="$HOME/Library/LaunchAgents"
mkdir -p "$LAUNCH_DIR" "$PROJECT_DIR/logs"

write_plist() {
  local label="$1"
  local hour="$2"
  local minute="$3"
  local args_xml="$4"
  local log_name="$5"
  local plist_path="$LAUNCH_DIR/${label}.plist"

  cat > "$plist_path" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>${label}</string>
  <key>WorkingDirectory</key>
  <string>${PROJECT_DIR}</string>
  <key>ProgramArguments</key>
  <array>
    <string>${PYTHON_BIN}</string>
    <string>${PROJECT_DIR}/workflows/cli.py</string>
${args_xml}
  </array>
  <key>StartCalendarInterval</key>
  <array>
    <dict><key>Weekday</key><integer>1</integer><key>Hour</key><integer>${hour}</integer><key>Minute</key><integer>${minute}</integer></dict>
    <dict><key>Weekday</key><integer>2</integer><key>Hour</key><integer>${hour}</integer><key>Minute</key><integer>${minute}</integer></dict>
    <dict><key>Weekday</key><integer>3</integer><key>Hour</key><integer>${hour}</integer><key>Minute</key><integer>${minute}</integer></dict>
    <dict><key>Weekday</key><integer>4</integer><key>Hour</key><integer>${hour}</integer><key>Minute</key><integer>${minute}</integer></dict>
    <dict><key>Weekday</key><integer>5</integer><key>Hour</key><integer>${hour}</integer><key>Minute</key><integer>${minute}</integer></dict>
  </array>
  <key>StandardOutPath</key>
  <string>${PROJECT_DIR}/logs/${log_name}.out.log</string>
  <key>StandardErrorPath</key>
  <string>${PROJECT_DIR}/logs/${log_name}.err.log</string>
</dict>
</plist>
EOF

  launchctl unload "$plist_path" 2>/dev/null || true
  launchctl load "$plist_path"
  echo "Loaded $plist_path"
}

write_plist "com.fund230.precheck" 13 55 "    <string>precheck</string>" "precheck"
write_plist "com.fund230.trade"    14 15 "    <string>run</string>
    <string>--notify-writer</string>" "trade"
write_plist "com.fund230.reconcile" 9 00 "    <string>reconcile</string>" "reconcile"

echo "Done. Check status with: launchctl list | grep com.fund230"
