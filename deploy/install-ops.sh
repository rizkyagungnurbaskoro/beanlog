#!/bin/sh
# Install, remove or inspect the launchd agents of the personal alpha (user agents, no sudo):
#   local.beanlog.backup            daily 03:00 Asia/Jakarta backup with retention (core-backup.sh --scheduled)
#   local.beanlog.atlas-controller  Atlas controller at login, after Docker is ready
#   local.beanlog.keep-awake-on-ac  caffeinate -s: no system sleep while on AC power (display may sleep;
#                                   battery behaviour unchanged; closed-lid operation is NOT attempted)
#   deploy/install-ops.sh install [all|backup|controller|awake]
#   deploy/install-ops.sh uninstall [all|backup|controller|awake]
#   deploy/install-ops.sh status
# Scripts are copied to ~/.local/share/beanlog-ops (launchd jobs cannot read ~/Desktop without a macOS
# privacy grant). Re-run `install` after updating the repository.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
OPS=$HOME/.local/share/beanlog-ops; LA=$HOME/Library/LaunchAgents; U=$(id -u)
L_BACKUP=local.beanlog.backup; L_CTL=local.beanlog.atlas-controller; L_AWAKE=local.beanlog.keep-awake-on-ac
ENVBLOCK="<key>EnvironmentVariables</key><dict><key>PATH</key><string>/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin</string><key>DOCKER_HOST</key><string>unix://$HOME/.docker/run/docker.sock</string></dict>"
head_() { printf '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0"><dict><key>Label</key><string>%s</string>\n' "$1"; }
copy_scripts() {
  mkdir -p "$OPS"; chmod 700 "$OPS"
  for f in core-backup.sh core-backup-verify.sh core-restore-test.sh core-status.sh alpha-backup.sh alpha-restore.sh backup_retention.py atlas-controller-start.sh; do
    cp "$HERE/$f" "$OPS/$f"; chmod 700 "$OPS/$f"; done
}
load() { # label plist
  plutil -lint "$2" >/dev/null || { echo "invalid plist $2" >&2; exit 1; }
  launchctl bootout "gui/$U/$1" >/dev/null 2>&1 || true
  launchctl bootstrap "gui/$U" "$2"; echo "loaded $1"
}
unload() { launchctl bootout "gui/$U/$1" >/dev/null 2>&1 && echo "unloaded $1" || echo "$1 was not loaded"; rm -f "$LA/$1.plist"; }
install_backup() {
  mkdir -p "$LA" "$HOME/Library/Logs"
  { head_ $L_BACKUP; cat <<P
<key>ProgramArguments</key><array><string>/bin/sh</string><string>$OPS/core-backup.sh</string><string>--scheduled</string></array>
$ENVBLOCK
<!-- 04:00 here = 03:00 Asia/Jakarta while this Mac is on Kuala Lumpur time (+08). The script itself decides "due"
     in Jakarta time, so this is only a trigger: a 15-minute check plus RunAtLoad catch up missed runs after sleep or power-off. -->
<key>StartCalendarInterval</key><dict><key>Hour</key><integer>4</integer><key>Minute</key><integer>0</integer></dict>
<key>StartInterval</key><integer>900</integer>
<key>RunAtLoad</key><true/>
<key>ProcessType</key><string>Background</string><key>LowPriorityIO</key><true/><key>Nice</key><integer>10</integer>
<key>StandardOutPath</key><string>$HOME/Library/Logs/beanlog-core-backup.launchd.log</string>
<key>StandardErrorPath</key><string>$HOME/Library/Logs/beanlog-core-backup.launchd.log</string>
</dict></plist>
P
  } > "$LA/$L_BACKUP.plist"; load $L_BACKUP "$LA/$L_BACKUP.plist"
}
install_controller() {
  mkdir -p "$LA"
  { head_ $L_CTL; cat <<P
<key>ProgramArguments</key><array><string>/bin/sh</string><string>$OPS/atlas-controller-start.sh</string></array>
$ENVBLOCK
<key>RunAtLoad</key><true/>
<key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
<key>ThrottleInterval</key><integer>30</integer>
<key>WorkingDirectory</key><string>$HOME</string>
<key>StandardOutPath</key><string>$HOME/.atlas/controller-launchd.log</string>
<key>StandardErrorPath</key><string>$HOME/.atlas/controller-launchd.log</string>
</dict></plist>
P
  } > "$LA/$L_CTL.plist"; load $L_CTL "$LA/$L_CTL.plist"
}
install_awake() {
  mkdir -p "$LA"
  { head_ $L_AWAKE; cat <<P
<key>ProgramArguments</key><array><string>/usr/bin/caffeinate</string><string>-s</string></array>
<key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
</dict></plist>
P
  } > "$LA/$L_AWAKE.plist"; load $L_AWAKE "$LA/$L_AWAKE.plist"
}
status() {
  for l in $L_BACKUP $L_CTL $L_AWAKE; do
    if launchctl print "gui/$U/$l" >/dev/null 2>&1; then echo "loaded    $l  ($(launchctl print "gui/$U/$l" | sed -n 's/^\tstate = //p' | head -1))"; else echo "not loaded $l"; fi; done
  echo "--- sleep assertions (PreventSystemSleep should be 1 on AC power)"; pmset -g assertions | grep -E "PreventSystemSleep|caffeinate" | head -3
  echo "--- power source"; pmset -g batt | head -1
  S=$HOME/.local/state/beanlog-backup/beanlog-core; echo "--- last successful scheduled/manual backup: $(cat "$S/last-success" 2>/dev/null || echo none)"
  tail -3 "$HOME/Library/Logs/beanlog-core-backup.log" 2>/dev/null | sed 's/^/    /'
}
what=${2:-all}
case "${1:-}" in
  install) copy_scripts
    case $what in all) install_awake; install_controller; install_backup;; backup) install_backup;; controller) install_controller;; awake) install_awake;; *) echo "unknown $what" >&2; exit 2;; esac ;;
  uninstall)
    case $what in all) unload $L_BACKUP; unload $L_CTL; unload $L_AWAKE; rm -rf "$OPS";; backup) unload $L_BACKUP;; controller) unload $L_CTL;; awake) unload $L_AWAKE;; *) echo "unknown $what" >&2; exit 2;; esac ;;
  status) status ;;
  *) sed -n 2,12p "$0"; exit 2 ;;
esac
