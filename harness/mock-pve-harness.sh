#!/usr/bin/env bash
# =============================================================================
#  Mock-PVE-Harness für install-signage.sh
#  Testet den Installer ohne Proxmox-Host: pct, pvesm, pveam, pvesh, qm, dpkg,
#  curl werden gefakt. Aufruf aus dem Repo-Root:
#      bash harness/mock-pve-harness.sh [install-signage.sh]
# =============================================================================
set -Eeuo pipefail

REPO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$REPO_ROOT"
SCRIPT="${1:-install-signage.sh}"
[[ -f "$SCRIPT" ]] || { echo "Installer nicht gefunden: $SCRIPT" >&2; exit 1; }

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
BIN="$TMP/bin"; STATE="$TMP/state"; mkdir -p "$BIN" "$STATE"
export MOCK_STATE="$STATE"
export TMPDIR="$TMP"

# ── Mocks ───────────────────────────────────────────────────────────────────
cat > "$BIN/pct" <<'MOCK'
#!/usr/bin/env bash
STATE="${MOCK_STATE:?}"
cmd="${1:-}"; shift || true

log() { printf '%s\n' "$*" >> "$STATE/$1.log"; }

case "$cmd" in
  list)
    echo "VMID       Status     Lock         Name"
    for f in "$STATE"/ct-*.conf; do
      [[ -e "$f" ]] || continue
      id="${f##*/ct-}"; id="${id%.conf}"
      name=$(awk -F': ' '/^hostname:/ {print $2; exit}' "$f")
      if [[ -e "$STATE/ct-$id.stopped" ]]; then st="stopped"; else st="running"; fi
      printf '%-10s %-10s %-12s %s\n' "$id" "$st" "" "${name:-signage}"
    done ;;
  status)
    id="${1:-}"
    if [[ -e "$STATE/ct-$id.conf" ]]; then
      if [[ -e "$STATE/ct-$id.stopped" ]]; then echo "status: stopped"; else echo "status: running"; fi
      exit 0
    fi
    echo "Configuration file does not exist" >&2; exit 1 ;;
  create)
    id="$1"; shift
    if [[ -e "$STATE/ct-$id.conf" ]]; then echo "CT $id exists" >&2; exit 1; fi
    printf '%s\n' "$*" > "$STATE/ct-$id-create.log"
    : > "$STATE/ct-$id.conf"
    tz="host"
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --hostname) echo "hostname: $2" >> "$STATE/ct-$id.conf"; shift 2 ;;
        --cores) echo "cores: $2" >> "$STATE/ct-$id.conf"; shift 2 ;;
        --memory) echo "memory: $2" >> "$STATE/ct-$id.conf"; shift 2 ;;
        --rootfs)
          stor="${2%%:*}"; size="${2##*:}"
          echo "rootfs: $stor:vm-$id-disk-0,size=${size}G" >> "$STATE/ct-$id.conf"; shift 2 ;;
        --timezone) tz="$2"; echo "timezone: $2" >> "$STATE/ct-$id.conf"; shift 2 ;;
        *) shift ;;
      esac
    done
    echo "onboot: 1" >> "$STATE/ct-$id.conf"
    echo "unprivileged: 1" >> "$STATE/ct-$id.conf"
    exit 0 ;;
  set)
    id="$1"; shift
    printf '%s\n' "set $id $*" >> "$STATE/set.log"
    if [[ "$1" == "--timezone" ]]; then
      grep -v '^timezone:' "$STATE/ct-$id.conf" > "$STATE/ct-$id.conf.new" 2>/dev/null || true
      mv "$STATE/ct-$id.conf.new" "$STATE/ct-$id.conf"
      echo "timezone: $2" >> "$STATE/ct-$id.conf"
    fi
    if [[ "$1" == "--onboot" ]]; then
      grep -v '^onboot:' "$STATE/ct-$id.conf" > "$STATE/ct-$id.conf.new" 2>/dev/null || true
      mv "$STATE/ct-$id.conf.new" "$STATE/ct-$id.conf"
      echo "onboot: 1" >> "$STATE/ct-$id.conf"
    fi
    exit 0 ;;
  start)
    id="${1:-}"; rm -f "$STATE/ct-$id.stopped"; log start "$id"; exit 0 ;;
  stop)
    id="${1:-}"; touch "$STATE/ct-$id.stopped"; log stop "$*"; exit 0 ;;
  destroy)
    id="${1:-}"; log destroy "$*"; rm -f "$STATE/ct-$id.conf" "$STATE/ct-$id.stopped"
    rm -rf "$STATE/fs/$id"; exit 0 ;;
  config)
    id="${1:-}"
    [[ -e "$STATE/ct-$id.conf" ]] || { echo "CT $id does not exist" >&2; exit 1; }
    cat "$STATE/ct-$id.conf"; exit 0 ;;
  push)
    id="$1"; src="$2"; dest="$3"
    printf '%s\n' "push $id $src -> $dest" >> "$STATE/push.log"
    mkdir -p "$STATE/fs/$id$(dirname "$dest")"
    cp "$src" "$STATE/fs/$id$dest"
    exit 0 ;;
  pull)
    id="$1"; src="$2"; dest="$3"
    printf '%s\n' "pull $id $src -> $dest" >> "$STATE/pull.log"
    if [[ -f "$STATE/fs/$id$src" ]]; then cp "$STATE/fs/$id$src" "$dest"; exit 0; fi
    echo "pull: source missing" >&2; exit 1 ;;
  exec)
    id="${1:-}"; shift || true
    [[ "${1:-}" == "--" ]] && shift
    # führendes "env PATH=..." entfernen
    if [[ "${1:-}" == "env" ]]; then
      shift
      while [[ "${1:-}" == *=* ]]; do shift; done
    fi
    printf '%s\n' "exec $id $*" >> "$STATE/exec.log"
    cmd1="${1:-}"
    case "$cmd1" in
      sh)
        shift 2 2>/dev/null || shift $#
        script="$*"
        case "$script" in
          *"command -v waitress-serve"*)
            [[ "${MOCK_NO_WAITRESS:-0}" == "1" ]] && exit 1
            exit 0 ;;
          *"cat /opt/signage/.env"*)
            [[ -f "$STATE/fs/$id/opt/signage/.env" ]] && cat "$STATE/fs/$id/opt/signage/.env"
            [[ -f "$STATE/fs/$id/etc/systemd/system/signage.service" ]] && cat "$STATE/fs/$id/etc/systemd/system/signage.service"
            exit 0 ;;
          *"apt-get"*|*"useradd"*|*"id -u signage"*|*"mkdir -p"*) exit 0 ;;
          *) exit 0 ;;
        esac ;;
      chpasswd)
        IFS= read -r line || line=""
        printf '%s\n' "$line" > "$STATE/rootpw-$id.txt"
        exit 0 ;;
      python3)
        # Login-Verifikation, Config-Erzeugung oder Import-Checks
        code="$*"
        case "$code" in
          *generate_password_hash*)
            IFS= read -r pw || pw=""
            mkdir -p "$STATE/fs/$id/opt/signage"
            python3 - "$pw" > "$STATE/fs/$id/opt/signage/config.json" <<'PY'
import json, sys
from werkzeug.security import generate_password_hash
print(json.dumps({"display_duration": 8, "transition": "fade", "shuffle": False,
                  "show_clock": True, "show_filename": False,
                  "admin_password_hash": generate_password_hash(sys.argv[1]),
                  "force_password_change": False, "playlist": []}, indent=2))
PY
            exit 0 ;;
          *admin/login*)
            IFS= read -r pw || pw=""
            if [[ "${MOCK_LOGIN_FAIL:-0}" == "1" ]]; then echo "fail:200"; exit 0; fi
            if [[ -n "${MOCK_EXPECT_ADMIN_PW:-}" && "$pw" != "$MOCK_EXPECT_ADMIN_PW" ]]; then echo "fail:200"; exit 0; fi
            echo "ok"; exit 0 ;;
          *"import PIL"*|*"import qrcode"*) exit 0 ;;
          *) exit 0 ;;
        esac ;;
      ip)
        echo "2: eth0    inet 10.120.1.99/24 scope global eth0"; exit 0 ;;
      hostname)
        echo "10.120.1.99"; exit 0 ;;
      df)
        echo "Avail"; echo "12000"; exit 0 ;;
      test)
        [[ "${2:-}" == "-f" ]] || exit 1
        [[ -f "$STATE/fs/$id${3:-}" ]] && exit 0 || exit 1 ;;
      sha256sum)
        [[ -f "$STATE/fs/$id${2:-}" ]] || exit 1
        sha256sum "$STATE/fs/$id${2:-}" | awk '{print $1"  "$2}'; exit 0 ;;
      systemctl)
        sub="${2:-}"
        case "$sub" in
          is-active) echo "active"; exit 0 ;;
          status) echo "● signage.service - MultiScreenSignage (mock)"; exit 0 ;;
          daemon-reload|enable|restart) printf '%s\n' "systemctl $*" >> "$STATE/exec.log"; exit 0 ;;
          *) exit 0 ;;
        esac ;;
      journalctl) echo "-- mock journal --"; exit 0 ;;
      tar)
        # Backup-Archiv anlegen
        mkdir -p "$STATE/fs/$id/tmp"
        echo "mock-backup-archive" > "$STATE/fs/$id/tmp/signage-backup.tar.gz"
        exit 0 ;;
      cat)
        if [[ -f "$STATE/fs/$id${2:-}" ]]; then cat "$STATE/fs/$id${2:-}"; fi
        exit 0 ;;
      rm)
        target="${2:-}"
        if [[ "$target" == "-f" ]]; then target="${3:-}"; fi
        rm -f "$STATE/fs/$id$target" 2>/dev/null || true
        exit 0 ;;
      mkdir|chown|chmod|useradd|ss) exit 0 ;;
      *) exit 0 ;;
    esac ;;
  *) exit 0 ;;
esac
MOCK

cat > "$BIN/pvesm" <<'MOCK'
#!/usr/bin/env bash
echo "Name             Type     Status     Total (KiB)      Used (KiB) Available (KiB)        %"
case "${MOCK_PVESM:-host}" in
  thin)
    echo "local             dir     active        71126168        43867428        23599988   61.68%"
    echo "local-lvm     lvmthin     active       165195776        20000000       145195776   12.00%" ;;
  full)
    echo "local             dir     active        71126168        70000000         1126168   98.42%"
    echo "local-lvm     lvmthin     active       165195776       164000000         1195776   99.28%" ;;
  *)
    echo "local             dir     active        71126168        40547808        26919608   57.01%"
    echo "local-lvm     lvmthin     active       165195776       132206179        32989596   80.03%" ;;
esac
MOCK

cat > "$BIN/pveam" <<'MOCK'
#!/usr/bin/env bash
case "${1:-}" in
  available)
    printf 'system          debian-12-standard_12.12-1_amd64.tar.zst\n'
    printf 'system          debian-13-standard_13.6-1_amd64.tar.zst\n'
    printf 'system          debian-13-standard_13.6-1_arm64.tar.zst\n'
    printf 'system          debian-12-standard_12.12-1_arm64.tar.zst\n' ;;
  list)
    echo "NAME                                                         SIZE"
    echo 'local:vztmpl/debian-12-standard_12.12-1_amd64.tar.zst    118.00MB'
    echo 'local:vztmpl/debian-13-standard_13.6-1_amd64.tar.zst    123.93MB'
    echo 'local:vztmpl/debian-13-standard_13.6-1_arm64.tar.zst    123.93MB' ;;
  download) printf 'download %s\n' "$*" >> "${MOCK_STATE}/pveam.log"; exit 0 ;;
  *) exit 0 ;;
esac
MOCK

cat > "$BIN/pvesh" <<'MOCK'
#!/usr/bin/env bash
[[ "${1:-} ${2:-}" == "get /cluster/nextid" ]] && echo "\"${MOCK_NEXTID:-125}\""
exit 0
MOCK

cat > "$BIN/qm" <<'MOCK'
#!/usr/bin/env bash
if [[ "${1:-}" == "status" ]]; then
  for id in ${MOCK_QM_IDS:-}; do
    [[ "$id" == "${2:-}" ]] && { echo "status: stopped"; exit 0; }
  done
fi
exit 1
MOCK

cat > "$BIN/dpkg" <<'MOCK'
#!/usr/bin/env bash
[[ "${1:-}" == "--print-architecture" ]] && echo "${MOCK_ARCH:-amd64}"
exit 0
MOCK

cat > "$BIN/curl" <<'MOCK'
#!/usr/bin/env bash
case "$*" in
  *"%{http_code}"*)
    [[ "${MOCK_HTTP_FAIL:-0}" == "1" ]] && { echo "000"; exit 7; }
    echo "200"; exit 0 ;;
  *) exit 0 ;;
esac
MOCK

cat > "$BIN/wget" <<'MOCK'
#!/usr/bin/env bash
case "$*" in
  *"-O /dev/null"*) exit 0 ;;
  *) exit 0 ;;
esac
MOCK

cat > "$BIN/openssl" <<'MOCK'
#!/usr/bin/env bash
[[ "${1:-}" == "rand" ]] && { echo "0123456789abcdef0123456789abcdef0123456789abcdef"; exit 0; }
exit 0
MOCK

chmod +x "$BIN"/*
export PATH="$BIN:$PATH"

# Root-Check im Test überspringen (Harness läuft evtl. nicht als root).
sed 's/^require_root() {$/require_root() { return 0  # MOCK/' "$SCRIPT" > "$TMP/install-under-test.sh"
UNDER_TEST="$TMP/install-under-test.sh"
chmod +x "$UNDER_TEST"

FAILED=0
LAST_OUT=""
run_case() { # <name> <erwarteter_exit> <befehl...>
  local name="$1" expected="$2"; shift 2
  local out rc
  set +e
  out=$("$@" 2>&1); rc=$?
  set -e
  if [[ "$rc" -ne "$expected" ]]; then
    echo "FAIL: $name (exit $rc, erwartet $expected)"
    printf '%s\n' "$out" | tail -n 30
    FAILED=1
  else
    echo "PASS: $name (exit $rc)"
  fi
  LAST_OUT="$out"
}
expect_contains() { # <name> <haystack> <needle>
  if [[ "$2" == *"$3"* ]]; then echo "PASS: $1"; else echo "FAIL: $1 – fehlt: $3"; FAILED=1; fi
}
expect_not_contains() {
  if [[ "$2" != *"$3"* ]]; then echo "PASS: $1"; else echo "FAIL: $1 – unerwartet enthalten: $3"; FAILED=1; fi
}
reset_state() { rm -rf "${STATE:?}"/*; : > "$TMP/signage-install.log"; }

# 1) --help
run_case "help" 0 bash "$UNDER_TEST" --help
expect_contains "help zeigt Optionen" "$LAST_OUT" "--non-interactive"
expect_contains "help zeigt admin-password" "$LAST_OUT" "--admin-password"

# 2) Install non-interactive: Thin-Pool zu voll (80%) -> Fallback auf dir-Storage "local"
reset_state
export MOCK_PVESM=host MOCK_ARCH=amd64 MOCK_EXPECT_ADMIN_PW=SehrSicheresPasswort123
run_case "install (host, thin zu voll)" 0 env CT_PASSWORD=RootPasswort12345 APP_PASSWORD=SehrSicheresPasswort123 bash "$UNDER_TEST" --local --non-interactive
expect_contains "Storage-Fallback auf local" "$LAST_OUT" "Storage automatisch gewählt: local"
expect_contains "Summary Admin-URL" "$LAST_OUT" "http://10.120.1.99:8080/admin"
expect_contains "Summary Player-URL" "$LAST_OUT" "http://10.120.1.99:8080/player"
expect_contains "Admin-PW am Ende der Summary" "$LAST_OUT" "│ Passwort : SehrSicheresPasswort123"
expect_contains "Root-PW am Ende der Summary" "$LAST_OUT" "│ Root-PW  : RootPasswort12345"
summary_tail=$(printf '%s\n' "$LAST_OUT" | tail -n 8)
expect_contains "Passwort steht am Ende (letzte Zeilen)" "$summary_tail" "SehrSicheresPasswort123"
expect_contains "Template debian-13" "$LAST_OUT" "debian-13-standard"
expect_contains "Login verifiziert" "$LAST_OUT" "Login mit dem Admin-Passwort funktioniert"
create_args=$(cat "$STATE/ct-125-create.log" 2>/dev/null || true)
expect_contains "pct create unprivileged" "$create_args" "--unprivileged 1"
expect_contains "pct create keyctl" "$create_args" "--features nesting=1,keyctl=1"
expect_contains "pct create hostname" "$create_args" "--hostname signage"
expect_contains "pct create rootfs auf local" "$create_args" "--rootfs local:8"
expect_contains "pct create timezone" "$create_args" "--timezone host"
expect_contains "onboot explizit gesetzt" "$(cat "$STATE/set.log" 2>/dev/null || true)" "set 125 --onboot 1"
expect_contains "root pw per stdin gesetzt" "$(cat "$STATE/rootpw-125.txt" 2>/dev/null || true)" "root:RootPasswort12345"
cfg_text=$(cat "$STATE/fs/125/opt/signage/config.json" 2>/dev/null || true)
expect_contains "config: force_password_change false" "$cfg_text" '"force_password_change": false'
expect_not_contains "config: kein Klartext-Passwort" "$cfg_text" "SehrSicheresPasswort123"
expect_contains "config: Admin-Hash vorhanden" "$cfg_text" "admin_password_hash"
env_text=$(cat "$STATE/fs/125/opt/signage/.env" 2>/dev/null || true)
expect_contains ".env: SIGNAGE_SECRET" "$env_text" "SIGNAGE_SECRET="
expect_contains "Unit: EnvironmentFile" "$(cat "$STATE/fs/125/etc/systemd/system/signage.service" 2>/dev/null || true)" "EnvironmentFile=/opt/signage/.env"
expect_contains "Unit: User signage" "$(cat "$STATE/fs/125/etc/systemd/system/signage.service" 2>/dev/null || true)" "User=signage"
expect_not_contains "Log enthält kein Admin-Passwort" "$(cat "$TMP/signage-install.log" 2>/dev/null || true)" "SehrSicheresPasswort123"
expect_not_contains "Log enthält kein Root-Passwort" "$(cat "$TMP/signage-install.log" 2>/dev/null || true)" "RootPasswort12345"

# 3) Gesunder Thin-Pool -> local-lvm
reset_state
export MOCK_PVESM=thin MOCK_EXPECT_ADMIN_PW=SehrSicheresPasswort123
run_case "install (thin frei)" 0 env CT_PASSWORD=RootPasswort12345 APP_PASSWORD=SehrSicheresPasswort123 bash "$UNDER_TEST" --local --non-interactive
expect_contains "Thin-Pool gewählt" "$LAST_OUT" "local-lvm (Thin-Pool"
expect_contains "rootfs auf local-lvm" "$(cat "$STATE/ct-125-create.log" 2>/dev/null || true)" "--rootfs local-lvm:8"

# 4) Alles voll -> Abbruch vor pct create
reset_state
export MOCK_PVESM=full
run_case "install (alles voll)" 1 env CT_PASSWORD=RootPasswort12345 APP_PASSWORD=SehrSicheresPasswort123 bash "$UNDER_TEST" --local --non-interactive
expect_contains "Abbruchmeldung" "$LAST_OUT" "Kein Storage hat genug freien Platz"
[[ ! -f "$STATE/ct-125-create.log" ]] && echo "PASS: kein pct create bei vollem Storage" || { echo "FAIL: pct create trotz vollem Storage"; FAILED=1; }

# 5) Admin-Passwort zu kurz -> Abbruch
reset_state
export MOCK_PVESM=host
run_case "kurzes Admin-Passwort" 1 env CT_PASSWORD=RootPasswort12345 APP_PASSWORD=kurz bash "$UNDER_TEST" --local --non-interactive
expect_contains "Passwortlänge-Meldung" "$LAST_OUT" "mindestens 12 Zeichen"

# 6) Static IP + Gateway + Hostname + Zeitzone + --admin-password Flag
reset_state
run_case "install mit statischer IP" 0 env CT_PASSWORD=RootPasswort12345 MOCK_EXPECT_ADMIN_PW=FlagPasswort1234567 bash "$UNDER_TEST" --local --non-interactive --admin-password FlagPasswort1234567 --ip 192.168.1.50/24 --gateway 192.168.1.1 --hostname mein-screen --timezone Europe/Berlin
expect_contains "create: statische IP+GW" "$(cat "$STATE/ct-125-create.log" 2>/dev/null || true)" "ip=192.168.1.50/24,gw=192.168.1.1"
expect_contains "create: hostname" "$(cat "$STATE/ct-125-create.log" 2>/dev/null || true)" "--hostname mein-screen"
expect_contains "create: timezone" "$(cat "$STATE/ct-125-create.log" 2>/dev/null || true)" "--timezone Europe/Berlin"
expect_contains "Summary zeigt Flag-Passwort" "$LAST_OUT" "FlagPasswort1234567"

# 7) ID-Kollision mit VM (qm) -> Fehler
reset_state
run_case "ID durch VM belegt" 1 env CTID=125 CT_PASSWORD=RootPasswort12345 APP_PASSWORD=SehrSicheresPasswort123 MOCK_QM_IDS=125 bash "$UNDER_TEST" --local --non-interactive
expect_contains "ID-belegt-Meldung" "$LAST_OUT" "bereits belegt"

# 8) next_free_id weicht belegter ID aus
reset_state
run_case "nächste freie ID nach qm-Kollision" 0 env CTID= APP_PASSWORD=SehrSicheresPasswort123 CT_PASSWORD=RootPasswort12345 MOCK_QM_IDS=125 MOCK_EXPECT_ADMIN_PW=SehrSicheresPasswort123 bash "$UNDER_TEST" --local --non-interactive
[[ -f "$STATE/ct-126-create.log" ]] && echo "PASS: weicht auf ID 126 aus" || { echo "FAIL: ID 126 nicht verwendet"; FAILED=1; }

# 9) One-Liner-Formen (bash -c "$code")
reset_state
code=$(cat "$UNDER_TEST")
export MOCK_PVESM=host MOCK_EXPECT_ADMIN_PW=SehrSicheresPasswort123
run_case "one-liner mit --" 0 env CT_PASSWORD=RootPasswort12345 APP_PASSWORD=SehrSicheresPasswort123 bash -c "$code" -- --local --non-interactive
reset_state
run_case "one-liner ohne Trenner (\$0=--non-interactive)" 0 env CT_PASSWORD=RootPasswort12345 APP_PASSWORD=SehrSicheresPasswort123 bash -c "$code" --local --non-interactive
reset_state
run_case "one-liner mit überzähligem Anführungszeichen" 0 env CT_PASSWORD=RootPasswort12345 APP_PASSWORD=SehrSicheresPasswort123 bash -c "$code" -- --local --non-interactive '"'

# 10) Update über One-Liner: Config bleibt erhalten, Service restart, kein neuer CT
config_before=$(sha256sum "$STATE/fs/125/opt/signage/config.json" | awk '{print $1}')
run_case "update über one-liner" 0 env CTID=125 bash -c "$code" -- --update --local
expect_contains "Update ok" "$LAST_OUT" "Konfiguration/Daten unverändert"
expect_contains "Update-Summary: Passwort unverändert" "$LAST_OUT" "Passwort : unverändert"
config_after=$(sha256sum "$STATE/fs/125/opt/signage/config.json" | awk '{print $1}')
[[ "$config_before" == "$config_after" ]] && echo "PASS: config.json unverändert" || { echo "FAIL: config.json geändert"; FAILED=1; }
expect_contains "Update startet Service neu" "$(cat "$STATE/exec.log" 2>/dev/null || true)" "systemctl restart signage"

# 11) Idempotenz: erneuter Install auf bestehendem CT -> Update statt Fehler
run_case "install auf bestehendem CT" 0 env CTID=125 APP_PASSWORD=SehrSicheresPasswort123 bash "$UNDER_TEST" --local --non-interactive
expect_contains "Idempotenz-Hinweis" "$LAST_OUT" "existiert bereits"
expect_not_contains "kein zweites Update-Prüfkommando nötig" "$LAST_OUT" "FEHLER"

# 12) Status / Uninstall-Schutz
run_case "status" 0 env CTID=125 bash "$UNDER_TEST" --status
expect_contains "Status zeigt Service" "$LAST_OUT" "Service   : active"
expect_contains "Status zeigt HTTP 200" "$LAST_OUT" "HTTP      : 200"
run_case "status ohne ID (Hostname-Suche)" 0 bash "$UNDER_TEST" --status
expect_contains "Container automatisch gefunden" "$LAST_OUT" "automatisch gefunden"
run_case "uninstall non-interactive ohne --yes" 1 env CTID=125 bash "$UNDER_TEST" --uninstall --non-interactive
expect_contains "Uninstall braucht --yes" "$LAST_OUT" "benötigt --yes"
run_case "uninstall mit --yes" 0 env CTID=125 bash "$UNDER_TEST" --uninstall --yes
expect_contains "destroy aufgerufen" "$(cat "$STATE/destroy.log" 2>/dev/null || true)" "destroy 125 --purge"

# 13) Backup (braucht bestehenden CT -> neu installieren)
reset_state
export MOCK_PVESM=host MOCK_EXPECT_ADMIN_PW=SehrSicheresPasswort123
run_case "reinstall für Backup" 0 env CT_PASSWORD=RootPasswort12345 APP_PASSWORD=SehrSicheresPasswort123 bash "$UNDER_TEST" --local --non-interactive
run_case "backup" 0 env CTID=125 bash "$UNDER_TEST" --backup --backup-dir "$TMP/backups"
expect_contains "Backup gespeichert" "$LAST_OUT" "Backup gespeichert"
if compgen -G "$TMP/backups/signage-125-*.tar.gz" >/dev/null; then echo "PASS: Backup-Datei angelegt"; else echo "FAIL: Backup-Datei fehlt"; FAILED=1; fi
expect_contains "Restore-Anleitung" "$LAST_OUT" "Wiederherstellen"

# 14) Unbekannte Option / HTTP-Fehler
run_case "unbekannte Option" 1 bash "$UNDER_TEST" --gibtwirklichnicht
expect_contains "Fehlermeldung unbekannte Option" "$LAST_OUT" "Unbekannte Option"
reset_state
run_case "Healthcheck schlägt fehl" 1 env CT_PASSWORD=RootPasswort12345 APP_PASSWORD=SehrSicheresPasswort123 MOCK_HTTP_FAIL=1 bash "$UNDER_TEST" --local --non-interactive
expect_contains "Healthcheck-Fehler" "$LAST_OUT" "Healthcheck fehlgeschlagen"

# 15) Login-Verifikation schlägt fehl
reset_state
run_case "Login-Verifikation schlägt fehl" 1 env CT_PASSWORD=RootPasswort12345 APP_PASSWORD=SehrSicheresPasswort123 MOCK_LOGIN_FAIL=1 bash "$UNDER_TEST" --local --non-interactive
expect_contains "Login-Fehler" "$LAST_OUT" "Login mit dem Admin-Passwort fehlgeschlagen"

# 16) arm64-Template
reset_state
export MOCK_ARCH=arm64 MOCK_PVESM=host MOCK_EXPECT_ADMIN_PW=SehrSicheresPasswort123
run_case "arm64 Template" 0 env CT_PASSWORD=RootPasswort12345 APP_PASSWORD=SehrSicheresPasswort123 bash "$UNDER_TEST" --local --non-interactive
expect_contains "arm64-Template gewählt" "$LAST_OUT" "debian-13-standard_13.6-1_arm64.tar.zst"

if ((FAILED)); then
  echo "ERGEBNIS: FEHLGESCHLAGEN"
  exit 1
fi
echo "ERGEBNIS: ALLE CASES GRÜN"
