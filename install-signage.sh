#!/usr/bin/env bash
# =============================================================================
#  🖼️ MultiScreenSignage – Proxmox VE One-Liner Installer
#  Repo: https://github.com/HatchetMan111/MultiScreenSignage
#
#  Erstellt einen unprivilegierten Debian-LXC, installiert die Flask-App
#  (Waitress, eigener Systemuser, .env/Config 600) und verifiziert UI + Login.
#
#  Installation (auf dem Proxmox-Host als root):
#    bash <(curl -s https://raw.githubusercontent.com/HatchetMan111/MultiScreenSignage/main/install-signage.sh)
#    oder:
#    bash -c "$(wget --no-cache --no-cookies -qLO - https://raw.githubusercontent.com/HatchetMan111/MultiScreenSignage/main/install-signage.sh)" -- --non-interactive
#
#  Update / Status / Backup / Entfernen:
#    ... --update | --status | --backup | --uninstall [--yes]
# =============================================================================
set -Eeuo pipefail

# ── App-Konstanten ──────────────────────────────────────────────────────────
APP_NAME="MultiScreenSignage"
APP_SLUG="signage"
APP_PORT=8080
REPO_URL="https://github.com/HatchetMan111/MultiScreenSignage"
REPO_RAW="https://raw.githubusercontent.com/HatchetMan111/MultiScreenSignage/main"
REPO_BRANCH="main"
RAW_URL="https://raw.githubusercontent.com/HatchetMan111/MultiScreenSignage/main/install-signage.sh"
INSTALL_DIR="/opt/signage"
SERVICE_NAME="signage"
HEALTH_PATH="/health"

DEFAULT_CPU=1
DEFAULT_RAM=1024          # MB – Flask + Pillow (Bildkomprimierung) + Uploads
DEFAULT_DISK=8            # GB – Medien-Uploads bis 500 MB/Datei
DEFAULT_SWAP=512          # MB
DEFAULT_BRIDGE="vmbr0"
DEFAULT_TZ="host"

# ── Von außen überschreibbarer Zustand ──────────────────────────────────────
CTID="${CTID:-}"
CT_HOSTNAME="${CT_HOSTNAME:-$APP_SLUG}"
CPU="${CPU:-$DEFAULT_CPU}"
RAM="${RAM:-$DEFAULT_RAM}"
DISK="${DISK:-$DEFAULT_DISK}"
SWAP="${SWAP:-$DEFAULT_SWAP}"
UNPRIV="${UNPRIV:-1}"
BRIDGE="${BRIDGE:-$DEFAULT_BRIDGE}"
STATIC_IP="${STATIC_IP:-}"       # z. B. 192.168.1.50/24, leer/dhcp = DHCP
GATEWAY="${GATEWAY:-}"
CT_PASSWORD="${CT_PASSWORD:-}"   # Root-Passwort des Containers (leer = generieren)
APP_PASSWORD="${APP_PASSWORD:-}" # Admin-Passwort der Web-UI (leer = generieren)
STORAGE="${STORAGE:-}"
TEMPLATE_STORAGE="${TEMPLATE_STORAGE:-}"
CT_TEMPLATE="${CT_TEMPLATE:-}"
TZ_MODE="${TZ_MODE:-$DEFAULT_TZ}"
BACKUP_DIR="${BACKUP_DIR:-/root/signage-backups}"

TEMPLATE_VOLID=""
TEMPLATE_BASENAME=""
CT_IP=""
APP_SRC=""
SERVICE_FILE=""
TMP_DIR=""
SHOW_ROOT_PW=""
SHOW_ADMIN_PW=""

ACTION="install"
NON_INTERACTIVE=0
ASSUME_YES=0
DEBUG=0
LOCAL_MODE=0
CURRENT_STAGE="Initialisierung"
LOGFILE="${TMPDIR:-/tmp}/signage-install.log"
_XTRACE_WAS_ON=0

# ── Ausgabe / Logging (ohne Secrets) ────────────────────────────────────────
if [[ -t 1 ]]; then
  GN=$'\033[1;32m'; YW=$'\033[1;33m'; RD=$'\033[1;31m'
  BL=$'\033[1;34m'; CL=$'\033[0m'
else
  GN=""; YW=""; RD=""; BL=""; CL=""
fi
log_line() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOGFILE" 2>/dev/null || true; }
msg_info() { printf '%s[INFO]%s %s\n' "$BL" "$CL" "$*"; log_line "[INFO] $*"; }
msg_ok()   { printf '%s[ OK ]%s %s\n' "$GN" "$CL" "$*"; log_line "[OK] $*"; }
msg_warn() { printf '%s[WARN]%s %s\n' "$YW" "$CL" "$*"; log_line "[WARN] $*"; }
msg_err()  { printf '%s[FAIL]%s %s\n' "$RD" "$CL" "$*" >&2; log_line "[FAIL] $*"; }
die()      { msg_err "$*"; exit 1; }

on_error() {
  local exit_code=$1 line=$2 cmd=$3
  {
    printf '\n==================== FEHLER ====================\n'
    printf 'Exit-Code : %s\n' "$exit_code"
    printf 'Zeile     : %s\n' "$line"
    printf 'Befehl    : %s\n' "$cmd"
    printf 'Phase     : %s\n' "$CURRENT_STAGE"
    printf 'CTID      : %s\n' "${CTID:-<noch nicht gesetzt>}"
    printf 'Logdatei  : %s\n' "$LOGFILE"
    printf 'Tipp      : erneut mit --debug für vollständigen Bash-Trace.\n'
    printf '================================================\n'
  } >&2
  if [[ -s "$LOGFILE" ]]; then
    printf '%s\n' '--- letzte Logzeilen ---' >&2
    tail -n 25 "$LOGFILE" >&2 || true
  fi
}
trap 'on_error "$?" "$LINENO" "$BASH_COMMAND"' ERR

cleanup() {
  if [[ -n "${TMP_DIR:-}" && -d "$TMP_DIR" ]]; then rm -rf "$TMP_DIR"; fi
}
trap cleanup EXIT

_xtrace_off() {
  case $- in *x*) _XTRACE_WAS_ON=1; set +x ;; *) _XTRACE_WAS_ON=0 ;; esac
}
_xtrace_restore() {
  if ((_XTRACE_WAS_ON)); then set -x; fi
}

# ── Hilfe / Argumente ───────────────────────────────────────────────────────
usage() {
  cat <<EOF
${APP_NAME} – Proxmox VE Installer

  bash install-signage.sh [Optionen]

Aktionen:
  --install            Neu installieren (Standard)
  --update             Vorhandene Installation aktualisieren (Code + Service)
  --status             Zustand von Container, Service und HTTP prüfen
  --backup             Medien + Konfiguration als .tar.gz sichern
  --uninstall          Container inkl. Daten entfernen (braucht --yes)

Optionen:
  --id NUM             Container-ID (Standard: nächste freie ID von Proxmox)
  --hostname NAME      Hostname des Containers (Standard: ${APP_SLUG})
  --cores NUM          CPU-Kerne (Standard: ${DEFAULT_CPU})
  --memory MB          RAM in MB (Standard: ${DEFAULT_RAM})
  --rootfs GB          RootFS-Größe in GB (Standard: ${DEFAULT_DISK})
  --swap MB            Swap in MB (Standard: ${DEFAULT_SWAP})
  --ip ADDR            Statische IP im CIDR-Format, z. B. 192.168.1.50/24 (leer/dhcp = DHCP)
  --gateway ADDR       Gateway bei statischer IP
  --bridge NAME        Netzwerk-Bridge (Standard: ${DEFAULT_BRIDGE})
  --storage NAME       Proxmox Storage für RootFS (Standard: automatisch, Thin-Pool bevorzugt)
  --template NAME      Template-Basename oder volle Vol-ID (Standard: Debian 13/12 passend zur Architektur)
  --template-storage S Storage für vztmpl-Templates (Standard: automatisch)
  --timezone TZ        Zeitzone (Standard: host = wie Proxmox-Host, oder z. B. Europe/Berlin)
  --password PW        Root-Passwort des Containers (leer = generieren)
  --admin-password PW  Admin-Passwort der Signage-Web-UI (mind. 12 Zeichen; leer = generieren)
  --backup-dir DIR     Zielordner für Backups (Standard: ${BACKUP_DIR})
  --local              Lokale Repo-Dateien statt GitHub-Download verwenden (Entwicklung)
  --non-interactive    Keine Rückfragen; Defaults + Umgebungsvariablen verwenden
  --yes, -y            Rückfragen automatisch bejahen (z. B. --uninstall --yes)
  --debug              Bash-Trace (set -x) für die Fehlersuche
  -h, --help           Diese Hilfe

Umgebungsvariablen: CTID CPU RAM DISK SWAP UNPRIV BRIDGE STATIC_IP GATEWAY
                    CT_PASSWORD APP_PASSWORD STORAGE TEMPLATE_STORAGE CT_TEMPLATE TZ_MODE

Beispiele:
  Standard-Installation (interaktiv):
    bash <(curl -s ${RAW_URL})
  Automatisiert:
    CTID=120 APP_PASSWORD=MeinSicheresPasswort12 bash <(curl -s ${RAW_URL}) --non-interactive
  Update:
    bash -c "\$(wget --no-cache --no-cookies -qLO - ${RAW_URL})" -- --update --id 120
EOF
}

parse_args() {
  local -a args=("$@")
  # bash -c "$(curl …)" --id 150  ->  $0="--id", $1="150"
  if [[ "$0" == -* && "$0" != "--" ]]; then
    args=("$0" "${args[@]}")
  fi
  local i=0 arg value
  local total=${#args[@]}
  while ((i < total)); do
    arg="${args[$i]}"
    case "$arg" in
      ""|"--"|"\""|"'") i=$((i + 1)); continue ;;
      --install)          ACTION="install"; i=$((i + 1)) ;;
      --update)           ACTION="update"; i=$((i + 1)) ;;
      --status)           ACTION="status"; i=$((i + 1)) ;;
      --uninstall)        ACTION="uninstall"; i=$((i + 1)) ;;
      --backup)           ACTION="backup"; i=$((i + 1)) ;;
      --yes|-y)           ASSUME_YES=1; i=$((i + 1)) ;;
      --debug|-x)         DEBUG=1; i=$((i + 1)) ;;
      --non-interactive)  NON_INTERACTIVE=1; i=$((i + 1)) ;;
      --local)            LOCAL_MODE=1; i=$((i + 1)) ;;
      -h|--help)          usage; exit 0 ;;
      --id|--hostname|--cores|--memory|--rootfs|--swap|--ip|--gateway|--bridge|\
      --storage|--template|--template-storage|--timezone|--password|--admin-password|--backup-dir)
        if ((i + 1 >= total)); then
          msg_err "Option ${arg} braucht einen Wert."
          exit 1
        fi
        value="${args[$((i + 1))]}"
        case "$arg" in
          --id)               CTID="$value" ;;
          --hostname)         CT_HOSTNAME="$value" ;;
          --cores)            CPU="$value" ;;
          --memory)           RAM="$value" ;;
          --rootfs)           DISK="$value" ;;
          --swap)             SWAP="$value" ;;
          --ip)               if [[ "$value" == "dhcp" || -z "$value" ]]; then STATIC_IP=""; else STATIC_IP="$value"; fi ;;
          --gateway)          GATEWAY="$value" ;;
          --bridge)           BRIDGE="$value" ;;
          --storage)          STORAGE="$value" ;;
          --template)         CT_TEMPLATE="$value" ;;
          --template-storage) TEMPLATE_STORAGE="$value" ;;
          --timezone)         TZ_MODE="$value" ;;
          --password)         CT_PASSWORD="$value" ;;
          --admin-password)   APP_PASSWORD="$value" ;;
          --backup-dir)       BACKUP_DIR="$value" ;;
        esac
        i=$((i + 2)) ;;
      *)
        msg_err "Unbekannte Option: ${arg}"
        usage >&2
        exit 1 ;;
    esac
  done
  if [[ -n "$STATIC_IP" && "$STATIC_IP" == "dhcp" ]]; then STATIC_IP=""; fi
}

require_root() {
  [[ ${EUID:-$(id -u)} -eq 0 ]] || {
    msg_err "Bitte als root ausführen (Proxmox-Shell oder 'sudo -i')."
    exit 1
  }
  command -v pct >/dev/null 2>&1 || {
    msg_err "pct nicht gefunden – läuft das auf einem Proxmox-VE-Host?"
    exit 1
  }
  command -v pvesh >/dev/null 2>&1 || {
    msg_err "pvesh nicht gefunden – läuft das auf einem Proxmox-VE-Host?"
    exit 1
  }
  if [[ "$ACTION" == "install" ]]; then
    command -v pveam >/dev/null 2>&1 || {
      msg_err "pveam nicht gefunden – ist Proxmox VE korrekt installiert?"
      exit 1
    }
  fi
}

# ── Interaktion ─────────────────────────────────────────────────────────────
can_prompt() { ((NON_INTERACTIVE == 0)) && [[ -t 0 ]]; }

ask() { # <prompt> <default> <zielvariable>
  local prompt=$1 default=$2 __var=$3 answer=""
  if ! can_prompt; then printf -v "$__var" '%s' "$default"; return 0; fi
  if [[ -n "$default" ]]; then
    read -erp "${prompt} [${default}]: " answer || answer=""
  else
    read -erp "${prompt}: " answer || answer=""
  fi
  printf -v "$__var" '%s' "${answer:-$default}"
}

ask_yes_no() { # <prompt> <default: y|n>
  local prompt=$1 default=${2:-n} hint="j/N" answer=""
  if [[ "$default" == "y" ]]; then hint="J/n"; fi
  if ! can_prompt; then [[ "$default" == "y" ]]; return; fi
  read -r -p "${prompt} [${hint}]: " answer || answer=""
  answer=${answer:-$default}
  [[ "$answer" =~ ^[jJyY]$ ]]
}

ask_password() { # <prompt> <zielvariable> – verdeckt, leer = generieren
  local prompt=$1 __var=$2 p1="" p2=""
  if ! can_prompt; then return 0; fi
  while true; do
    read -rsp "${prompt} (leer = automatisch generieren): " p1 || p1=""
    echo
    if [[ -z "$p1" ]]; then printf -v "$__var" ''; return 0; fi
    if ((${#p1} < 12)); then msg_warn "Mindestens 12 Zeichen."; continue; fi
    read -rsp "Passwort wiederholen: " p2 || p2=""
    echo
    if [[ "$p1" == "$p2" ]]; then printf -v "$__var" '%s' "$p1"; return 0; fi
    msg_warn "Passwörter stimmen nicht überein."
  done
}

gen_password() {
  openssl rand -hex 12 2>/dev/null || printf '%s%s' "$(date +%s%N)" "$RANDOM" | sha256sum | cut -c1-24
}

# ── Container-Helfer / Validierung ──────────────────────────────────────────
container_exists() {
  local id=${1:-$CTID} out
  out=$(pct status "$id" 2>/dev/null) || return 1
  [[ "$out" == *status:* ]]
}

container_running() {
  local out
  out=$(pct status "$CTID" 2>/dev/null) || return 1
  [[ "$out" == *running* ]]
}

id_in_use() {
  local id=$1
  if pct status "$id" &>/dev/null; then return 0; fi
  if command -v qm >/dev/null 2>&1; then
    if qm status "$id" &>/dev/null; then return 0; fi
  fi
  return 1
}

next_free_id() {
  local id
  id=$(pvesh get /cluster/nextid --output-format json 2>/dev/null || true)
  id=${id//\"/}
  id=${id//[[:space:]]/}
  if [[ ! "$id" =~ ^[0-9]+$ ]]; then id=100; fi
  while id_in_use "$id"; do id=$((id + 1)); done
  printf '%s\n' "$id"
}

validate_ctid() {
  local id=$1
  [[ "$id" =~ ^[0-9]+$ ]] || { msg_err "Container-ID muss numerisch sein."; return 1; }
  ((id >= 100 && id <= 999999999)) || { msg_err "Container-ID muss zwischen 100 und 999999999 liegen."; return 1; }
  if id_in_use "$id"; then
    msg_err "ID ${id} ist bereits belegt (Container oder VM)."
    return 1
  fi
  return 0
}

validate_positive_int() { # <wert> <name>
  local value=$1 name=$2
  [[ "$value" =~ ^[0-9]+$ ]] && ((value > 0)) || { msg_err "${name} muss eine positive Zahl sein (war: ${value})."; exit 1; }
}

validate_hostname() {
  [[ "$CT_HOSTNAME" =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$ ]] || {
    msg_err "Ungültiger Hostname '${CT_HOSTNAME}' – erlaubt: Kleinbuchstaben, Ziffern, Bindestriche."
    exit 1
  }
}

validate_network_args() {
  if [[ -n "$STATIC_IP" ]]; then
    [[ "$STATIC_IP" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}/[0-9]{1,2}$ ]] || {
      msg_err "Ungültige statische IP '${STATIC_IP}' – Format z. B. 192.168.1.50/24."
      exit 1
    }
    if [[ -n "$GATEWAY" && ! "$GATEWAY" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then
      msg_err "Ungültiges Gateway '${GATEWAY}' – Format z. B. 192.168.1.1."
      exit 1
    fi
  fi
}

ct_exec() {
  pct exec "$CTID" -- env PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" "$@"
}

resolve_existing_ctid() {
  if [[ -n "$CTID" ]]; then
    container_exists "$CTID" || { msg_err "Container ${CTID} existiert nicht."; exit 1; }
    return 0
  fi
  local id=""
  id=$(pct list 2>/dev/null | LC_ALL=C awk -v n="$CT_HOSTNAME" '
    NR > 1 { for (i = 2; i <= NF; i++) if ($i == n) { print $1; exit } }' || true)
  if [[ -n "$id" ]]; then
    CTID="$id"
    msg_info "Container ${CTID} (${CT_HOSTNAME}) automatisch gefunden"
    return 0
  fi
  if ! can_prompt; then
    msg_err "Kein Container für '${CT_HOSTNAME}' gefunden – --id <CTID> setzen."
    exit 1
  fi
  ask "Container-ID der bestehenden Installation" "" CTID
  [[ -n "$CTID" ]] || { msg_err "Keine Container-ID angegeben."; exit 1; }
  container_exists "$CTID" || { msg_err "Container ${CTID} existiert nicht."; exit 1; }
}

# ── Storage: Thin-Pools zuerst, aber nur mit Reserve ────────────────────────
select_storage() {
  CURRENT_STAGE="Storage-Auswahl"
  if [[ -n "$STORAGE" ]]; then
    local names
    names=$(pvesm status --content rootdir 2>/dev/null | LC_ALL=C awk 'NR > 1 { print $1 }' || true)
    if ! printf '%s\n' "$names" | grep -qx "$STORAGE"; then
      msg_err "Storage '${STORAGE}' existiert nicht oder unterstützt kein rootdir."
      exit 1
    fi
    msg_warn "Storage '${STORAGE}' explizit vorgegeben – Platz/Reserve bitte selbst geprüft haben."
    return 0
  fi

  # PVE 9 druckt KiB (Header enthält "KiB"), ältere Versionen Bytes.
  local -a rows=()
  mapfile -t rows < <(pvesm status --content rootdir 2>/dev/null | LC_ALL=C awk '
    NR == 1 { kib = ($0 ~ /KiB/) ? 1 : 0; next }
    $3 != "active" { next }
    {
      total = $4
      avail = $(NF - 1)
      div = kib ? 1048576 : 1073741824
      printf "%s %s %.1f %.1f\n", $1, $2, total / div, avail / div
    }')

  local thin_pick="" thin_avail="" other_pick="" other_avail=""
  local row name type total_gb avail_gb reserve_gb fits
  for row in "${rows[@]}"; do
    read -r name type total_gb avail_gb <<< "$row"
    case "$type" in
      lvmthin|zfspool|btrfs)
        reserve_gb=$(LC_ALL=C awk -v t="$total_gb" 'BEGIN { r = t + 0; r = r * 0.25; if (r < 5) r = 5; printf "%.1f", r }')
        fits=$(LC_ALL=C awk -v a="$avail_gb" -v d="$DISK" -v r="$reserve_gb" \
          'BEGIN { a += 0; d += 0; r += 0; print (a - d >= r) ? "1" : "0" }')
        if ((fits)) && [[ -z "$thin_pick" ]]; then thin_pick="$name"; thin_avail="$avail_gb"; fi
        ;;
      dir|lvm)
        fits=$(LC_ALL=C awk -v a="$avail_gb" -v d="$DISK" 'BEGIN { a += 0; d += 0; print (a >= d) ? "1" : "0" }')
        if ((fits)) && [[ -z "$other_pick" ]]; then other_pick="$name"; other_avail="$avail_gb"; fi
        ;;
    esac
  done

  if [[ -n "$thin_pick" ]]; then
    STORAGE="$thin_pick"
    msg_info "Storage automatisch gewählt: ${STORAGE} (Thin-Pool, ${thin_avail} GB frei)"
  elif [[ -n "$other_pick" ]]; then
    STORAGE="$other_pick"
    msg_info "Storage automatisch gewählt: ${STORAGE} (${other_avail} GB frei)"
    msg_info "Hinweis: Thin-Pool hatte nicht genug Platz/Reserve – daher ${STORAGE}."
  else
    msg_err "Kein Storage hat genug freien Platz für ${DISK} GB (Thin-Pool zusätzlich mit 25 %/min. 5 GB Reserve)."
    msg_info "pvesm status prüfen, aufräumen, kleineres --rootfs wählen oder STORAGE explizit setzen."
    exit 1
  fi
}

# ── Template ────────────────────────────────────────────────────────────────
select_template() {
  CURRENT_STAGE="Template"
  local arch tpl ver=""
  arch=$(dpkg --print-architecture 2>/dev/null || echo amd64)
  if [[ -n "$CT_TEMPLATE" ]]; then
    if [[ "$CT_TEMPLATE" == *":"* || "$CT_TEMPLATE" == *"/"* ]]; then
      TEMPLATE_VOLID="$CT_TEMPLATE"
      msg_ok "Template (explizit): ${TEMPLATE_VOLID}"
      return 0
    fi
    TEMPLATE_BASENAME="$CT_TEMPLATE"
  else
    msg_info "Aktualisiere Template-Liste (pveam update)"
    pveam update >/dev/null 2>&1 || msg_warn "pveam update fehlgeschlagen – nutze vorhandene Liste"
    for ver in 13 12; do
      tpl=$(pveam available --section system 2>/dev/null \
        | LC_ALL=C awk -v p="^debian-${ver}-standard_" -v a="_${arch}.tar" \
            '$2 ~ p && index($2, a) { print $2 }' | sort -V | tail -n1 || true)
      if [[ -n "$tpl" ]]; then break; fi
    done
    [[ -n "$tpl" ]] || {
      msg_err "Kein Debian-Template (13 oder 12) für Architektur '${arch}' verfügbar."
      exit 1
    }
    TEMPLATE_BASENAME="$tpl"
  fi

  local tpl_storage="$TEMPLATE_STORAGE"
  if [[ -z "$tpl_storage" ]]; then
    tpl_storage=$(pvesm status --content vztmpl 2>/dev/null \
      | LC_ALL=C awk 'NR > 1 && $3 == "active" { print $1; exit }' || true)
    if [[ -z "$tpl_storage" ]]; then tpl_storage="local"; fi
  fi
  TEMPLATE_STORAGE="$tpl_storage"
  msg_info "Lade/Prüfe Template ${TEMPLATE_BASENAME} auf ${TEMPLATE_STORAGE}"
  pveam download "$TEMPLATE_STORAGE" "$TEMPLATE_BASENAME" >/dev/null 2>&1 || true
  TEMPLATE_VOLID=$(pveam list "$TEMPLATE_STORAGE" 2>/dev/null | LC_ALL=C awk -v b="$TEMPLATE_BASENAME" '
    {
      line = $0
      sub(/^.*\//, "", line)
      sub(/[[:space:]].*$/, "", line)
      if (line == b) { print $1; exit }
    }' || true)
  [[ -n "$TEMPLATE_VOLID" ]] || {
    msg_err "Template ${TEMPLATE_BASENAME} wurde nicht in '${TEMPLATE_STORAGE}' gefunden (pveam list ${TEMPLATE_STORAGE})."
    exit 1
  }
  msg_ok "Template: ${TEMPLATE_VOLID}"
}

# ── App-Quellen ─────────────────────────────────────────────────────────────
download_file() { # <url> <ziel>
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL --connect-timeout 10 --max-time 60 --retry 2 "$1" -o "$2"
  elif command -v wget >/dev/null 2>&1; then
    wget -qO "$2" --timeout=10 --tries=2 "$1"
  else
    return 1
  fi
}

download_app() {
  CURRENT_STAGE="App-Download"
  if ((LOCAL_MODE)); then
    local script_dir
    script_dir="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || echo ".")"
    if [[ ! -f "$script_dir/signage-app/app.py" && -f "$PWD/signage-app/app.py" ]]; then
      script_dir="$PWD"
    fi
    [[ -f "$script_dir/signage-app/app.py" ]] || { msg_err "--local: signage-app/ nicht gefunden neben dem Script oder im aktuellen Verzeichnis."; exit 1; }
    APP_SRC="$script_dir/signage-app"
    if [[ -f "$script_dir/deploy/signage.service" ]]; then SERVICE_FILE="$script_dir/deploy/signage.service"; else SERVICE_FILE=""; fi
    msg_ok "Lokale Dateien: ${APP_SRC}"
    return 0
  fi

  TMP_DIR=$(mktemp -d /tmp/signage-install-XXXXXX)
  mkdir -p "$TMP_DIR/app/templates" "$TMP_DIR/app/static" "$TMP_DIR/deploy"
  local files=(
    "app.py" "auth.py" "config_store.py" "media.py" "state.py" "widgets.py" "web.py" "api.py"
    "requirements.txt"
    "static/app.css" "static/style.css" "static/sw.js"
    "static/icon-192.png" "static/icon-512.png" "static/icon-maskable-512.png"
    "static/apple-touch-icon-180.png"
    "templates/admin.html" "templates/login.html" "templates/player.html"
    "templates/admin_widgets.html" "templates/admin_screens.html"
    "templates/admin_screen_edit.html" "templates/error.html"
  )
  local f
  for f in "${files[@]}"; do
    if ! download_file "${REPO_RAW}/signage-app/${f}" "$TMP_DIR/app/${f}"; then
      die "Download fehlgeschlagen: signage-app/${f} – Repository erreichbar? ${REPO_URL}"
    fi
  done
  if ! download_file "${REPO_RAW}/deploy/signage.service" "$TMP_DIR/deploy/signage.service"; then
    die "Download fehlgeschlagen: deploy/signage.service"
  fi
  APP_SRC="$TMP_DIR/app"
  SERVICE_FILE="$TMP_DIR/deploy/signage.service"
  msg_ok "App-Dateien geladen"
}

# ── Container anlegen ───────────────────────────────────────────────────────
create_container() {
  CURRENT_STAGE="Container-Erstellung"
  local net="name=eth0,bridge=${BRIDGE}"
  if [[ -n "$STATIC_IP" ]]; then
    net+=",ip=${STATIC_IP}"
    if [[ -n "$GATEWAY" ]]; then net+=",gw=${GATEWAY}"; fi
  else
    net+=",ip=dhcp"
  fi

  local -a args=(
    "$CTID" "$TEMPLATE_VOLID"
    --hostname "$CT_HOSTNAME"
    --cores "$CPU"
    --memory "$RAM"
    --swap "$SWAP"
    --rootfs "${STORAGE}:${DISK}"
    --net0 "$net"
    --unprivileged "$UNPRIV"
    --features "nesting=1,keyctl=1"
    --onboot 1
    --start 0
    --timezone "$TZ_MODE"
    --description "${APP_NAME} - ${REPO_URL}"
  )
  msg_info "Erstelle Container ${CTID}: ${CPU} vCPU, ${RAM} MB RAM, ${DISK} GB Disk, ${STORAGE}"
  pct create "${args[@]}"
  # PVE 9 setzt onboot nicht immer zuverlässig aus --onboot heraus.
  pct set "$CTID" --onboot 1 >/dev/null
  local onboot
  onboot=$(pct config "$CTID" 2>/dev/null | LC_ALL=C awk -F': ' '/^onboot:/ { print $2; exit }' || true)
  [[ "$onboot" == "1" ]] || { msg_err "onboot konnte nicht gesetzt werden (Wert: ${onboot:-leer})."; exit 1; }
  pct start "$CTID" >/dev/null
  msg_ok "Container ${CTID} erstellt und gestartet"
}

wait_for_container() {
  CURRENT_STAGE="Container-Start"
  local i
  for ((i = 1; i <= 60; i++)); do
    if container_running; then break; fi
    sleep 1
  done
  if ! container_running; then
    msg_err "Container ${CTID} läuft nach 60 s nicht."
    exit 1
  fi

  for ((i = 1; i <= 90; i++)); do
    CT_IP=$(ct_exec ip -4 -o addr show dev eth0 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | head -n1 || true)
    if [[ -n "$CT_IP" ]]; then break; fi
    sleep 1
  done
  if [[ -z "$CT_IP" ]]; then
    CT_IP=$(ct_exec hostname -I 2>/dev/null | awk '{print $1}' || true)
  fi
  if [[ -z "$CT_IP" ]]; then
    msg_err "Container ${CTID} hat keine IPv4-Adresse erhalten."
    ct_exec ip addr 2>/dev/null || true
    exit 1
  fi
  msg_ok "Container-IP: ${CT_IP}"
}

set_root_password() {
  CURRENT_STAGE="Root-Passwort"
  local rc=0
  _xtrace_off
  printf 'root:%s\n' "$CT_PASSWORD" | pct exec "$CTID" -- chpasswd || rc=$?
  _xtrace_restore
  if ((rc != 0)); then msg_err "Root-Passwort konnte nicht gesetzt werden."; exit 1; fi
  msg_ok "Root-Passwort gesetzt"
}

# ── App im Container installieren ───────────────────────────────────────────
install_base_packages() {
  CURRENT_STAGE="Pakete installieren"
  msg_info "Installiere Python + Basis-Pakete im Container (apt mit Lock-Retry)"
  ct_exec sh -c '
    set -eu
    export DEBIAN_FRONTEND=noninteractive
    ok=0
    for attempt in 1 2 3 4 5; do
      if apt-get update -qq -o Acquire::Retries=3 \
        && apt-get install -y -qq python3 python3-pip python3-flask python3-werkzeug curl ca-certificates fonts-dejavu-core; then
        ok=1
        break
      fi
      echo "apt-Versuch ${attempt} fehlgeschlagen (evtl. Lock) – warte 10 s" >&2
      sleep 10
    done
    [ "$ok" -eq 1 ] || { echo "apt-Installation nach 5 Versuchen fehlgeschlagen" >&2; exit 1; }
    apt-get check >/dev/null
  '
  msg_ok "Python + Basis-Pakete installiert"
}

install_optional_packages() {
  CURRENT_STAGE="Optionale Pakete"
  ct_exec sh -c 'export DEBIAN_FRONTEND=noninteractive; apt-get install -y -qq python3-pil python3-qrcode python3-waitress >/dev/null 2>&1 || true' || true
  if ! ct_exec python3 -c 'import PIL' >/dev/null 2>&1; then
    msg_warn "python3-pil nicht verfügbar – installiere Pillow via pip"
    ct_exec pip3 install --break-system-packages -q Pillow || msg_warn "Pillow nicht installiert – Uploads funktionieren ohne Bildkomprimierung"
  fi
  if ! ct_exec python3 -c 'import qrcode' >/dev/null 2>&1; then
    msg_warn "python3-qrcode nicht verfügbar – installiere qrcode via pip"
    ct_exec pip3 install --break-system-packages -q qrcode || msg_warn "qrcode nicht installiert – QR-Widget nicht verfügbar"
  fi
  if ! ct_exec sh -c 'command -v waitress-serve >/dev/null 2>&1'; then
    msg_warn "python3-waitress nicht verfügbar – installiere waitress via pip"
    ct_exec pip3 install --break-system-packages -q waitress || msg_warn "waitress nicht installiert – Fallback auf Flask-Server"
  fi
  msg_ok "Optionale Abhängigkeiten geprüft (Pillow, qrcode, waitress)"
}

ensure_container_user() {
  CURRENT_STAGE="Dienstbenutzer"
  ct_exec sh -c 'id -u signage >/dev/null 2>&1 || useradd --system --home-dir /opt/signage --shell /usr/sbin/nologin signage'
  ct_exec mkdir -p "$INSTALL_DIR/media" "$INSTALL_DIR/templates" "$INSTALL_DIR/static"
}

push_app_files() {
  CURRENT_STAGE="App-Dateien kopieren"
  msg_info "Kopiere App-Dateien nach ${INSTALL_DIR}"
  local f
  for f in "$APP_SRC"/*.py; do
    if [[ -f "$f" ]]; then pct push "$CTID" "$f" "$INSTALL_DIR/$(basename "$f")"; fi
  done
  if [[ -f "$APP_SRC/requirements.txt" ]]; then
    pct push "$CTID" "$APP_SRC/requirements.txt" "$INSTALL_DIR/requirements.txt"
  fi
  for f in "$APP_SRC"/templates/*.html; do
    if [[ -f "$f" ]]; then pct push "$CTID" "$f" "$INSTALL_DIR/templates/$(basename "$f")"; fi
  done
  for f in "$APP_SRC"/static/*; do
    if [[ -f "$f" ]]; then pct push "$CTID" "$f" "$INSTALL_DIR/static/$(basename "$f")"; fi
  done
  msg_ok "App-Dateien kopiert"
}

create_initial_config() {
  CURRENT_STAGE="Konfiguration"
  msg_info "Lege config.json mit Admin-Passwort an"
  local rc=0
  _xtrace_off
  printf '%s\n' "$APP_PASSWORD" | ct_exec python3 -c '
import json, sys
from werkzeug.security import generate_password_hash
pw = sys.stdin.readline().rstrip("\n")
cfg = {
    "display_duration": 8,
    "transition": "fade",
    "shuffle": False,
    "show_clock": True,
    "show_filename": False,
    "admin_password_hash": generate_password_hash(pw),
    "force_password_change": False,
    "playlist": [],
}
with open("/opt/signage/config.json", "w", encoding="utf-8") as fh:
    json.dump(cfg, fh, indent=2)
' || rc=$?
  _xtrace_restore
  if ((rc != 0)); then msg_err "config.json konnte nicht angelegt werden."; exit 1; fi
  msg_ok "config.json angelegt (Admin-Passwort gehasht, 600)"
}

write_env_file() {
  CURRENT_STAGE="Konfiguration (.env)"
  local raw existing_secret secret tmp_env
  raw=$(ct_exec sh -c 'cat /opt/signage/.env 2>/dev/null; cat /etc/systemd/system/signage.service 2>/dev/null' || true)
  existing_secret=$(printf '%s\n' "$raw" | sed -n 's/.*SIGNAGE_SECRET=\([^[:space:]]*\).*/\1/p' | head -n1)
  secret="$existing_secret"
  if [[ -z "$secret" ]]; then
    msg_info "Generiere neues Session-Secret"
    secret=$(openssl rand -hex 32 2>/dev/null || head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')
  else
    msg_info "Vorhandenes Session-Secret wird beibehalten (Logins bleiben gültig)"
  fi
  tmp_env=$(mktemp)
  printf 'SIGNAGE_HOST=0.0.0.0\nSIGNAGE_PORT=%s\nSIGNAGE_SECRET=%s\n' "$APP_PORT" "$secret" > "$tmp_env"
  pct push "$CTID" "$tmp_env" "$INSTALL_DIR/.env"
  rm -f "$tmp_env"
  ct_exec chown signage:signage "$INSTALL_DIR/.env"
  ct_exec chmod 600 "$INSTALL_DIR/.env"
  msg_ok ".env geschrieben (600, Besitzer signage)"
}

configure_permissions() {
  CURRENT_STAGE="Dateirechte"
  ct_exec chown -R signage:signage "$INSTALL_DIR"
  if ct_exec test -f "$INSTALL_DIR/config.json"; then
    ct_exec chmod 600 "$INSTALL_DIR/config.json"
  fi
  if ct_exec test -f "$INSTALL_DIR/.env"; then
    ct_exec chmod 600 "$INSTALL_DIR/.env"
  fi
  ct_exec chmod 750 "$INSTALL_DIR/media"
  msg_ok "Dateirechte gesetzt (signage:signage, Config/.env 600)"
}

write_systemd_unit() {
  CURRENT_STAGE="systemd-Service"
  [[ -n "$SERVICE_FILE" && -f "$SERVICE_FILE" ]] || {
    msg_err "systemd-Unit-Vorlage fehlt (deploy/signage.service)."
    exit 1
  }
  local unit_src="$SERVICE_FILE"
  local tmp_unit=""
  if ! ct_exec sh -c 'command -v waitress-serve >/dev/null 2>&1'; then
    msg_warn "Waitress nicht verfügbar – Fallback auf Flasks eingebauten Server"
    tmp_unit=$(mktemp)
    sed 's#^ExecStart=.*#ExecStart=/usr/bin/python3 /opt/signage/app.py#' "$SERVICE_FILE" > "$tmp_unit"
    unit_src="$tmp_unit"
  fi
  pct push "$CTID" "$unit_src" "/etc/systemd/system/${SERVICE_NAME}.service"
  if [[ -n "$tmp_unit" ]]; then rm -f "$tmp_unit"; fi
  ct_exec systemctl daemon-reload
  ct_exec systemctl enable "$SERVICE_NAME" >/dev/null 2>&1 || true
  ct_exec systemctl restart "$SERVICE_NAME"
  msg_ok "systemd-Service ${SERVICE_NAME}.service eingerichtet und neu gestartet"
}

ensure_correct_timezone() {
  CURRENT_STAGE="Zeitzone"
  local current
  current=$(pct config "$CTID" 2>/dev/null | LC_ALL=C awk -F': ' '/^timezone:/ { print $2; exit }' || true)
  if [[ "$current" != "$TZ_MODE" ]]; then
    msg_info "Setze Container-Zeitzone auf ${TZ_MODE}"
    pct set "$CTID" --timezone "$TZ_MODE" >/dev/null
    msg_ok "Zeitzone gesetzt: ${TZ_MODE}"
  fi
}

check_disk_space() {
  local min_mb=${1:-200} avail_mb
  avail_mb=$(ct_exec df --output=avail -m /opt 2>/dev/null | tail -n1 | tr -d ' ' || true)
  if [[ -n "$avail_mb" && "$avail_mb" =~ ^[0-9]+$ ]] && ((avail_mb < min_mb)); then
    msg_warn "Nur noch ${avail_mb} MB frei in ${INSTALL_DIR} (Upload-Limit 500 MB/Datei)."
    msg_warn "Speicher freigeben oder vergrößern: pct resize ${CTID} rootfs +2G"
  fi
}

http_status() { # <url> -> HTTP-Code (000 bei Fehler)
  local url=$1 code=""
  if command -v curl >/dev/null 2>&1; then
    code=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 "$url" 2>/dev/null || true)
  elif command -v wget >/dev/null 2>&1; then
    if wget -q -O /dev/null --timeout=5 "$url" >/dev/null 2>&1; then code="200"; else code="000"; fi
  fi
  if [[ -z "$code" ]]; then code="000"; fi
  printf '%s' "$code"
}

diagnose() {
  msg_info "---- Diagnose ----"
  ct_exec systemctl status "$SERVICE_NAME" --no-pager -l 2>&1 | tail -n 20 || true
  ct_exec journalctl -u "$SERVICE_NAME" -n 60 --no-pager 2>&1 || true
  ct_exec ss -ltnp 2>/dev/null || true
}

verify_service() {
  CURRENT_STAGE="Verifikation"
  local i active=0 code="000" url="http://${CT_IP}:${APP_PORT}${HEALTH_PATH}"
  for ((i = 1; i <= 45; i++)); do
    if ct_exec systemctl is-active --quiet "$SERVICE_NAME" 2>/dev/null; then active=1; break; fi
    sleep 2
  done
  if ((active == 0)); then
    msg_err "Service ${SERVICE_NAME} ist NICHT aktiv."
    diagnose
    exit 1
  fi
  msg_ok "Service ${SERVICE_NAME} ist aktiv"
  for ((i = 1; i <= 60; i++)); do
    code=$(http_status "$url")
    if [[ "$code" == "200" ]]; then break; fi
    sleep 2
  done
  if [[ "$code" != "200" ]]; then
    msg_err "Healthcheck fehlgeschlagen: ${url} -> HTTP ${code}"
    diagnose
    exit 1
  fi
  msg_ok "Healthcheck: ${url} -> HTTP ${code}"
}

verify_login() {
  CURRENT_STAGE="Login-Verifikation"
  local result=""
  _xtrace_off
  result=$(printf '%s\n' "$APP_PASSWORD" | ct_exec python3 -c '
import sys, urllib.parse, urllib.request, urllib.error
pw = sys.stdin.readline().rstrip("\n")
port = sys.argv[1] if len(sys.argv) > 1 else "8080"
data = urllib.parse.urlencode({"password": pw}).encode()
req = urllib.request.Request("http://127.0.0.1:%s/admin/login" % port, data=data, method="POST")
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None
opener = urllib.request.build_opener(NoRedirect)
try:
    resp = opener.open(req, timeout=10)
    code = resp.status
except urllib.error.HTTPError as e:
    code = e.code
print("ok" if code in (302, 303) else "fail:%s" % code)
' "$APP_PORT" 2>/dev/null || true)
  _xtrace_restore
  if [[ "$result" == "ok" ]]; then
    msg_ok "Login mit dem Admin-Passwort funktioniert"
    return 0
  fi
  msg_err "Login mit dem Admin-Passwort fehlgeschlagen (${result:-keine Antwort})."
  return 1
}

install_fresh() {
  CURRENT_STAGE="Installation"
  install_base_packages
  install_optional_packages
  ensure_container_user
  push_app_files
  create_initial_config
  write_env_file
  configure_permissions
  check_disk_space
  ensure_correct_timezone
  write_systemd_unit
  verify_service
  if ! verify_login; then diagnose; exit 1; fi
}

update_existing() {
  CURRENT_STAGE="Update"
  container_exists "$CTID" || { msg_err "Container ${CTID} existiert nicht."; exit 1; }
  if ! container_running; then
    msg_info "Container ${CTID} ist gestoppt – wird gestartet"
    pct start "$CTID" >/dev/null
  fi
  wait_for_container

  local hash_before="" hash_after=""
  if ct_exec test -f "$INSTALL_DIR/config.json"; then
    hash_before=$(ct_exec sha256sum "$INSTALL_DIR/config.json" 2>/dev/null | awk '{print $1}' || true)
  fi
  msg_info "Aktualisiere ${APP_NAME} aus ${REPO_URL} (${REPO_BRANCH})"
  download_app
  install_base_packages
  install_optional_packages
  ensure_container_user
  push_app_files
  write_env_file
  configure_permissions
  ensure_correct_timezone
  write_systemd_unit

  hash_after=$(ct_exec sha256sum "$INSTALL_DIR/config.json" 2>/dev/null | awk '{print $1}' || true)
  if [[ -n "$hash_before" && "$hash_before" == "$hash_after" ]]; then
    msg_ok "Konfiguration/Daten unverändert (config.json SHA-256 ${hash_after:0:12}…)"
  elif [[ -n "$hash_after" ]]; then
    msg_warn "Konfigurations-Hash hat sich geändert (vorher: ${hash_before:-–}, nachher: ${hash_after:0:12}…)"
  fi
  verify_service
}

# ── Sondermodi ──────────────────────────────────────────────────────────────
status_script() {
  CURRENT_STAGE="Status"
  resolve_existing_ctid
  local state="stopped" svc="inactive" ip="" code="000" host
  host=$(pct config "$CTID" 2>/dev/null | LC_ALL=C awk -F': ' '/^hostname:/ { print $2; exit }' || true)
  if container_running; then
    state="running"
    if ct_exec systemctl is-active --quiet "$SERVICE_NAME" 2>/dev/null; then svc="active"; fi
    ip=$(ct_exec hostname -I 2>/dev/null | awk '{print $1}' || true)
    if [[ -z "$ip" ]]; then
      ip=$(ct_exec ip -4 -o addr show dev eth0 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | head -n1 || true)
    fi
    if [[ -n "$ip" ]]; then
      code=$(http_status "http://${ip}:${APP_PORT}${HEALTH_PATH}")
    fi
  fi
  printf '  Container : %s (%s)\n' "$CTID" "${host:-$CT_HOSTNAME}"
  printf '  Zustand   : %s\n' "$state"
  printf '  Service   : %s (%s)\n' "$svc" "$SERVICE_NAME"
  printf '  IP        : %s\n' "${ip:-<keine>}"
  printf '  HTTP      : %s -> http://%s:%s%s\n' "$code" "${ip:-<ip>}" "$APP_PORT" "$HEALTH_PATH"
  if [[ "$state" == "running" && "$svc" == "active" ]]; then return 0; fi
  exit 1
}

backup_script() {
  CURRENT_STAGE="Backup"
  resolve_existing_ctid
  if ! container_running; then
    msg_info "Container ${CTID} ist gestoppt – wird für das Backup gestartet"
    pct start "$CTID" >/dev/null
    wait_for_container
  fi
  mkdir -p "$BACKUP_DIR"
  local ts archive size
  ts=$(date +%Y%m%d-%H%M%S)
  archive="${BACKUP_DIR}/signage-${CTID}-${ts}.tar.gz"
  msg_info "Erstelle Archiv im Container"
  if ! ct_exec tar -czf /tmp/signage-backup.tar.gz -C "$INSTALL_DIR" media config.json .env 2>/dev/null; then
    ct_exec tar -czf /tmp/signage-backup.tar.gz -C "$INSTALL_DIR" media config.json
  fi
  pct pull "$CTID" /tmp/signage-backup.tar.gz "$archive" || {
    msg_err "Kopieren des Backups fehlgeschlagen"
    exit 1
  }
  ct_exec rm -f /tmp/signage-backup.tar.gz
  size=$(du -h "$archive" 2>/dev/null | cut -f1 || true)
  msg_ok "Backup gespeichert: ${archive} (${size:-?})"
  printf '\n  Wiederherstellen:\n'
  printf '    pct push %s %s /tmp/restore.tar.gz\n' "$CTID" "$archive"
  printf '    pct exec %s -- tar -xzf /tmp/restore.tar.gz -C %s\n' "$CTID" "$INSTALL_DIR"
  printf '    pct exec %s -- chown -R signage:signage %s\n' "$CTID" "$INSTALL_DIR"
  printf '    pct exec %s -- systemctl restart %s\n' "$CTID" "$SERVICE_NAME"
}

uninstall_script() {
  CURRENT_STAGE="Uninstall"
  resolve_existing_ctid
  if ((ASSUME_YES == 0)); then
    if ! can_prompt; then
      msg_err "Uninstall im non-interactive Modus benötigt --yes."
      exit 1
    fi
    if ! ask_yes_no "Container ${CTID} (${APP_NAME}) inklusive Medien, Konfiguration und Backups im Container wirklich löschen?" n; then
      msg_info "Abgebrochen."
      exit 0
    fi
  fi
  if container_running; then
    pct stop "$CTID" --timeout 60 >/dev/null 2>&1 || pct stop "$CTID" >/dev/null 2>&1 || true
    sleep 2
  fi
  pct destroy "$CTID" --purge
  msg_ok "Container ${CTID} (${APP_NAME}) entfernt."
  msg_info "Eigene Backups unter ${BACKUP_DIR} sowie Host-Snapshots bitte separat prüfen/löschen."
}

# ── Zusammenfassung ─────────────────────────────────────────────────────────
print_summary() {
  local url_admin="http://${CT_IP}:${APP_PORT}/admin"
  local url_player="http://${CT_IP}:${APP_PORT}/player"
  local rootfs storage_info disk_info cores_info mem_info
  rootfs=$(pct config "$CTID" 2>/dev/null | LC_ALL=C awk -F': ' '/^rootfs:/ { print $2; exit }' || true)
  storage_info="${STORAGE:-}"
  if [[ -z "$storage_info" && -n "$rootfs" ]]; then storage_info="${rootfs%%:*}"; fi
  disk_info=$(printf '%s\n' "$rootfs" | sed -n 's/.*size=\([^,]*\).*/\1/p')
  if [[ -z "$disk_info" ]]; then disk_info="${DISK}G"; fi
  cores_info=$(pct config "$CTID" 2>/dev/null | LC_ALL=C awk -F': ' '/^cores:/ { print $2; exit }' || true)
  mem_info=$(pct config "$CTID" 2>/dev/null | LC_ALL=C awk -F': ' '/^memory:/ { print $2; exit }' || true)

  printf '\n'
  msg_ok "${APP_NAME} ist bereit."
  printf '  Admin     : %s%s%s\n' "$GN" "$url_admin" "$CL"
  printf '  Player    : %s%s%s\n' "$GN" "$url_player" "$CL"
  printf '  CTID      : %s (%s)\n' "$CTID" "$CT_HOSTNAME"
  printf '  Ressourcen: %s vCPU, %s MB RAM, %s Disk%s\n' \
    "${cores_info:-$CPU}" "${mem_info:-$RAM}" "$disk_info" "${storage_info:+ (${storage_info})}"
  printf '  Update    : CTID=%s bash -c "$(wget --no-cache --no-cookies -qLO - %s)" -- --update\n' "$CTID" "$RAW_URL"
  printf '  Status    : CTID=%s bash -c "$(wget --no-cache --no-cookies -qLO - %s)" -- --status\n' "$CTID" "$RAW_URL"
  printf '  Backup    : CTID=%s bash -c "$(wget --no-cache --no-cookies -qLO - %s)" -- --backup\n' "$CTID" "$RAW_URL"
  printf '  Entfernen : CTID=%s bash -c "$(wget --no-cache --no-cookies -qLO - %s)" -- --uninstall --yes\n' "$CTID" "$RAW_URL"
  printf '  Konsole   : pct enter %s\n' "$CTID"
  printf '  Hinweis   : Volle PWA-Installierbarkeit/Offline braucht HTTPS (oder localhost); im LAN-HTTP funktionieren Player + „Zum Home-Bildschirm“ (iOS) eingeschränkt.\n'
  # Am Ende immer die Anmeldedaten ausgeben – klar sichtbar unter der URL.
  printf '\n'
  printf '  ┌─ Anmeldung Admin-UI ─────────────────────────────────────────────\n'
  printf '  │ URL      : %s%s%s\n' "$GN" "$url_admin" "$CL"
  if [[ -n "$SHOW_ADMIN_PW" ]]; then
    printf '  │ Passwort : %s%s%s\n' "$GN" "$SHOW_ADMIN_PW" "$CL"
    printf '  │ Hinweis  : einmalig angezeigt – jetzt notieren; in der UI unter „Passwort ändern“ änderbar.\n'
  else
    printf '  │ Passwort : unverändert (das bei der Installation gesetzte Admin-Passwort)\n'
  fi
  if [[ -n "$SHOW_ROOT_PW" ]]; then
    printf '  │ Root-PW  : %s (einmalig – für Konsole/SSH, nicht für die Web-UI)\n' "$SHOW_ROOT_PW"
  fi
  printf '  └──────────────────────────────────────────────────────────────────\n'
}

# ── Hauptablauf ─────────────────────────────────────────────────────────────
main() {
  parse_args "$@"
  require_root
  : > "$LOGFILE" 2>/dev/null || LOGFILE="/dev/null"
  if ((DEBUG)); then set -x; fi

  case "$ACTION" in
    update)
      resolve_existing_ctid
      update_existing
      print_summary
      exit 0 ;;
    status)
      status_script
      exit 0 ;;
    backup)
      backup_script
      exit 0 ;;
    uninstall)
      uninstall_script
      exit 0 ;;
  esac

  # ── Neuinstallation ──
  if [[ -z "$CTID" ]]; then
    CTID=$(next_free_id)
  fi

  # Idempotenz: existiert der Container schon? Dann Update anbieten statt Fehler.
  if container_exists "$CTID"; then
    msg_warn "Container ${CTID} existiert bereits."
    if ask_yes_no "Vorhandene Installation in ${CTID} aktualisieren?" y; then
      update_existing
      print_summary
      exit 0
    fi
    msg_info "Abgebrochen – nichts geändert."
    exit 0
  fi

  if can_prompt; then
    local input
    ask "Container-ID" "$CTID" input
    while ! validate_ctid "$input"; do ask "Container-ID" "$CTID" input; done
    CTID="$input"
    ask "CPU-Kerne" "$CPU" CPU
    ask "RAM in MB" "$RAM" RAM
    ask "Disk in GB" "$DISK" DISK
    ask "Hostname" "$CT_HOSTNAME" CT_HOSTNAME
    if ask_yes_no "Unprivileged Container (empfohlen)?" y; then
      UNPRIV=1
    else
      UNPRIV=0
      msg_warn "Privileged Container: mehr Rechte im Host-Kernel – nur wenn die App es zwingend braucht."
    fi
    ask "Statische IP (CIDR, leer = DHCP)" "$STATIC_IP" STATIC_IP
    if [[ -n "$STATIC_IP" && "$STATIC_IP" != "dhcp" ]]; then
      ask "Gateway (z. B. 192.168.1.1)" "$GATEWAY" GATEWAY
    elif [[ "$STATIC_IP" == "dhcp" ]]; then
      STATIC_IP=""
    fi
    ask "Zeitzone (host = wie Proxmox-Host, oder z. B. Europe/Berlin)" "$TZ_MODE" TZ_MODE
    ask_password "Root-Passwort für Container ${CTID}" CT_PASSWORD
    if [[ -z "$CT_PASSWORD" ]]; then CT_PASSWORD=$(gen_password); fi
    ask_password "Admin-Passwort für die Signage-Web-UI (mind. 12 Zeichen)" APP_PASSWORD
    if [[ -z "$APP_PASSWORD" ]]; then APP_PASSWORD=$(gen_password); fi
  fi

  validate_positive_int "$CPU" "CPU-Kerne"
  validate_positive_int "$RAM" "RAM"
  validate_positive_int "$DISK" "Disk-Größe"
  validate_positive_int "$SWAP" "Swap"
  validate_hostname
  validate_network_args
  validate_ctid "$CTID" || exit 1

  if [[ -z "$CT_PASSWORD" ]]; then CT_PASSWORD=$(gen_password); fi
  if [[ -z "$APP_PASSWORD" ]]; then
    APP_PASSWORD=$(gen_password)
    msg_warn "Kein Admin-Passwort angegeben – Zufallspasswort generiert (wird unten einmalig angezeigt)."
  elif ((${#APP_PASSWORD} < 12)); then
    msg_err "Das Admin-Passwort muss mindestens 12 Zeichen haben."
    exit 1
  fi
  SHOW_ROOT_PW="$CT_PASSWORD"
  SHOW_ADMIN_PW="$APP_PASSWORD"

  select_storage
  select_template
  download_app
  create_container
  wait_for_container
  set_root_password
  install_fresh
  print_summary
}

main "$@"
