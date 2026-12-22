#!/bin/bash
# Turns the weekday 6:30 pm run of the paper funds on or off. Usage: scripts/fund_schedule.sh on|off|now|status
set -euo pipefail
name=com.stocktrading.paperfund
root="$(cd "$(dirname "$0")/.." && pwd)"
plist="$HOME/Library/LaunchAgents/$name.plist"
domain="gui/$(id -u)"

case "${1:-status}" in
on)
  mkdir -p "$root/data/fund" "$(dirname "$plist")"
  days=""
  for d in 1 2 3 4 5; do
    days+="<dict><key>Weekday</key><integer>$d</integer><key>Hour</key><integer>18</integer><key>Minute</key><integer>30</integer></dict>"
  done
  cat > "$plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$name</string>
<key>WorkingDirectory</key><string>$root</string>
<key>ProgramArguments</key><array><string>/bin/bash</string><string>$root/scripts/fund_daily.sh</string></array>
<key>EnvironmentVariables</key><dict><key>PATH</key><string>$(dirname "$(command -v uv)"):$(dirname "$(command -v claude)"):/usr/bin:/bin</string></dict>
<key>StartCalendarInterval</key><array>$days</array>
<key>StandardOutPath</key><string>$root/data/fund/run.log</string>
<key>StandardErrorPath</key><string>$root/data/fund/run.log</string>
</dict></plist>
PLIST
  plutil -lint -s "$plist"
  launchctl bootout "$domain/$name" 2>/dev/null || true
  launchctl bootstrap "$domain" "$plist"
  echo "On. Runs weekdays at 6:30 pm, or when the Mac next wakes." ;;
off)
  launchctl bootout "$domain/$name" 2>/dev/null || true
  rm -f "$plist"
  echo "Off." ;;
now) launchctl kickstart "$domain/$name"; echo "Started. Log: $root/data/fund/run.log" ;;
status) launchctl print "$domain/$name" 2>/dev/null | grep -E "state =|last exit|runs =" || echo "Off." ;;
*) echo "Usage: $0 on|off|now|status"; exit 1 ;;
esac
