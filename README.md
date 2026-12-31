# 🖼️ MultiScreenSignage

> **Schlanker Digital-Signage-Server** für Proxmox LXC – mit **Multi-Screen-Support, PWA-Player, Widgets und Notfall-Override**.
> Bilder & Videos hochladen, auf beliebig vielen Tablets/Smart-TVs anzeigen – jeder Screen mit eigener Playlist, eigenem Layout und eigenen Einstellungen.
> **Keine Cloud, keine Abos, kein Vendor-Lock-in.**

![Vorschaubild der Web-UI von MultiScreenSignage](docs/preview.png)

<details>
<summary>📱 Mobile Ansicht (390 px)</summary>

![Mobile Ansicht der Admin-UI](docs/preview-mobile.png)

</details>

[![MIT License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Supports aarch64 Architecture](https://img.shields.io/badge/aarch64-yes-green.svg)]()
[![Supports amd64 Architecture](https://img.shields.io/badge/amd64-yes-green.svg)]()

---

## 🚀 Der Einzeiler

Auf dem Proxmox-VE-Host **als root** ausführen:

```bash
bash -c "$(wget --no-cache --no-cookies -qLO - https://raw.githubusercontent.com/HatchetMan111/MultiScreenSignage/main/install-signage.sh)"
```

Das Script fragt nach Container-ID, CPU/RAM/Disk, Hostname, statischer IP (optional), Zeitzone sowie Root- und Admin-Passwort (verdeckt, leer = automatisch generieren). Danach läuft alles automatisch:

- legt einen **unprivilegierten Debian-LXC** (13, Fallback 12) mit `nesting=1,keyctl=1`, `onboot=1` und passender Storage-Wahl an (Thin-Pool nur mit Reserve, sonst `dir`/`lvm`),
- installiert Python, Flask, Pillow, qrcode & Waitress (mit apt-Lock-Retry und pip-Fallback),
- legt den Dienstuser **`signage`**, `/opt/signage/.env` (600) und `config.json` (600) an – **kein Default-Passwort**,
- richtet den gehärteten systemd-Service `signage.service` ein und startet ihn,
- verifiziert Service, `GET /health` (HTTP 200) und **den Login mit dem gewählten Admin-Passwort**,
- zeigt am Ende Admin-URL, Player-URL, CT-ID, Ressourcen sowie Update-/Status-/Backup-/Entfernen-Befehle mit der echten Raw-URL und schließt mit einem hervorgehobenen Block **„Anmeldung Admin-UI“** ab: Admin-URL + Admin-Passwort (einmalig, bei `--update` Hinweis „unverändert“) + Root-Passwort für die Konsole.

**Automatisiert (ohne Rückfragen):**

```bash
CTID=120 APP_PASSWORD='MeinSicheresPasswort12' \
bash -c "$(wget --no-cache --no-cookies -qLO - https://raw.githubusercontent.com/HatchetMan111/MultiScreenSignage/main/install-signage.sh)" -- --non-interactive
```

Ohne `APP_PASSWORD` wird ein Zufallspasswort generiert und einmal in der Zusammenfassung angezeigt. Die ältere Aufrufform `bash <(curl -s …/install-signage.sh)` funktioniert weiterhin.

<details>
<summary>⚙️ Optionen &amp; Umgebungsvariablen</summary>

| Option | Default | Beschreibung |
|---|---|---|
| `--id NUM` | nächste freie ID | Container-ID (wird gegen `pct` **und** `qm` geprüft) |
| `--hostname NAME` | `signage` | Hostname des Containers |
| `--cores NUM` | `1` | CPU-Kerne |
| `--memory MB` | `1024` | RAM in MB |
| `--rootfs GB` | `8` | RootFS-Größe in GB |
| `--swap MB` | `512` | Swap in MB |
| `--ip ADDR` | `dhcp` | Statische IP im CIDR-Format, z. B. `192.168.1.50/24` |
| `--gateway ADDR` | – | Gateway bei statischer IP |
| `--bridge NAME` | `vmbr0` | Netzwerk-Bridge |
| `--storage NAME` | automatisch | Storage für RootFS (Thin-Pool bevorzugt, nur mit 25 %/min. 5 GB Reserve; sonst `dir`/`lvm`) |
| `--template NAME` | automatisch | Template-Basename oder volle Vol-ID (Debian 13, Fallback 12, passend zur Architektur `amd64`/`arm64`) |
| `--template-storage S` | automatisch | Storage für `vztmpl`-Templates |
| `--timezone TZ` | `host` | `host` (wie Proxmox-Host) oder IANA-Zeitzone, z. B. `Europe/Berlin` |
| `--password PW` | generiert | Root-Passwort des Containers |
| `--admin-password PW` | generiert | Admin-Passwort der Web-UI (mind. 12 Zeichen) |
| `--non-interactive` | – | keine Rückfragen; Defaults + Umgebungsvariablen |
| `--yes`, `-y` | – | Rückfragen automatisch bejahen (Pflicht für `--uninstall` in Skripten) |
| `--debug` | – | vollständiger Bash-Trace (`set -x`) |
| `--local` | – | lokale Repo-Dateien statt GitHub-Download (Entwicklung) |
| `--backup-dir DIR` | `/root/signage-backups` | Zielordner für `--backup` |

Umgebungsvariablen: `CTID`, `CPU`, `RAM`, `DISK`, `SWAP`, `UNPRIV`, `BRIDGE`, `STATIC_IP`, `GATEWAY`, `CT_PASSWORD`, `APP_PASSWORD`, `STORAGE`, `TEMPLATE_STORAGE`, `CT_TEMPLATE`, `TZ_MODE`.

Weitere Aktionen über denselben veröffentlichten Einzeiler:

```bash
# Update (Code + Service; config.json & Medien bleiben unangetastet)
bash -c "$(wget --no-cache --no-cookies -qLO - https://raw.githubusercontent.com/HatchetMan111/MultiScreenSignage/main/install-signage.sh)" -- --update --id 109

# Status (Container, Service, IP, HTTP-Healthcheck)
bash -c "$(wget --no-cache --no-cookies -qLO - https://raw.githubusercontent.com/HatchetMan111/MultiScreenSignage/main/install-signage.sh)" -- --status --id 109

# Backup (Medien + config.json + .env als .tar.gz auf den Host)
bash -c "$(wget --no-cache --no-cookies -qLO - https://raw.githubusercontent.com/HatchetMan111/MultiScreenSignage/main/install-signage.sh)" -- --backup --id 109

# Entfernen (Container inkl. Daten; ohne --yes mit Rückfrage)
bash -c "$(wget --no-cache --no-cookies -qLO - https://raw.githubusercontent.com/HatchetMan111/MultiScreenSignage/main/install-signage.sh)" -- --uninstall --id 109 --yes
```

</details>

### Ressourcen

| Lastprofil | vCPU | RAM | Disk |
|---|---|---|---|
| leicht (wenige Bilder, 1–2 Screens) | 1 | 512–1024 MB | 4–8 GB |
| Standard (empfohlener Default) | 1 | 1024 MB | 8 GB |
| viele Videos / große Uploads (bis 500 MB/Datei) | 2 | 2048 MB | 16 GB+ |

---

## ✨ Features

| Feature | Beschreibung |
|---|---|
| 📤 **Drag-&-Drop-Upload** | Bilder (JPG, PNG, GIF, WebP, BMP) & Videos (MP4, WebM, MOV) per Admin-UI, automatische Bildkomprimierung auf max. 2560 px |
| 📋 **Playlist-Editor** | Reihenfolge per Drag & Drop, Dauer pro Bild, Shuffle-Modus, Ausblenden, Zeitpläne |
| ✍️ **Text-Slides** | Schnelle Textmeldungen („Heute geschlossen“, Angebote) mit Farbe & Icon, inkl. Schnellvorlagen |
| ⏰ **Zeitsteuerung** | Wochentage, Uhrzeitfenster (auch über Mitternacht), Ablaufdatum pro Element |
| 🖥️🖥️ **Multi-Screen** | Beliebig viele unabhängige Screens mit eigener Playlist, Layout, Hintergrund und Wiedergabe-Einstellungen; Live-Online-Status, QR-Code zum Verbinden, 1-Klick-Duplizieren |
| 🖼️🖼️ **2×2-Raster & Split-Layouts** | Vollbild, Haupt+Ticker, Haupt+Seitenleiste, 2er-Split, 2×2-Raster mit vier völlig unabhängigen Bereichen |
| 🎬 **Fullscreen-Player** | Fade-/Slide-Übergänge, Ken-Burns, optional Uhr & Dateiname, automatische Text-Anpassung an Zonengröße und Textlänge |
| 🚨 **Notfall-Override** | Ein Klick überschreibt sofort ALLE Screens mit Text oder eigenem Bild/Video – unabhängig von Playlist/Layout/Zeitplan |
| 🧩 **5 Widgets + Öffnungszeiten** | Wetter (Open-Meteo), Countdown, ÖPNV (transport.rest), QR-Code (lokal), News-Ticker (RSS/Text) – einzeln schaltbar unter `/admin/widgets` |
| 🕐 **Öffnungszeiten-Widget** | „Geöffnet bis …“ / „Geschlossen“ als Banner, rotierendes Element oder deaktiviert; unterstützt Zeitfenster über Mitternacht |
| 📱 **Kiosk-Modus ohne App** | Tap-to-Fullscreen (Android/Desktop) oder „Zum Home-Bildschirm hinzufügen“ (iOS/Android) mit Manifest, Icons und Service Worker |
| 📶 **PWA & Offline-Verhalten** | Player-App-Shell wird offline angezeigt mit klarer Meldung „Keine Verbindung“ (Live-Slides werden nie gecacht); Details siehe unten |
| 🔐 **Sicherheit** | Kein Default-Passwort, Passwort-Hashing, Login-Rate-Limit, sicheres Session-Cookie, Open-Redirect-Schutz, Dienstuser `signage`, `.env`/Config `600`, gehärtete systemd-Unit |
| 📺 **Jeder Browser** | Läuft auf Tablet, Smart-TV, Handy, Laptop – keine App nötig |
| 🔧 **REST-API** | Alles programmierbar für Automationen & eigene Tools |
| 🐧 **Proxmox LXC** | Unprivilegierter Debian-Container, `onboot: 1`, automatische Zeitzone |
| 🚀 **Ein-Befehl-Install** | Einzeiler auf dem Proxmox-Host – inkl. Verifikation von Service, Healthcheck und Login |

---

## 🧭 Produktiv nutzen – Schritt für Schritt

1. **Vorbereiten & sichern:** Vor der Installation Snapshot/Backup des Proxmox-Hosts bzw. der bestehenden CTs/VMs anlegen (`vzdump`), genug Storage-Platz prüfen (`pvesm status`), nächste freie CT-ID notieren (`pvesh get /cluster/nextid`) und optional eine feste IP/DHCP-Reservierung einplanen. Der Installer ist idempotent: existiert der Container bereits, bietet er ein Update an.
2. **Installieren:** Einzeiler auf dem Proxmox-Host als root ausführen. Die Abfragen (ID, CPU/RAM/Disk, Hostname, unprivileged, IP, Zeitzone, Root- und Admin-Passwort) beantworten – oder `--non-interactive` mit `APP_PASSWORD`/`CT_PASSWORD` nutzen. Die Ausgabe mit URL, CT-ID und Passwörtern sicher notieren (Passwörter werden nur einmal am Ende angezeigt).
3. **Erster Login & Zugänge:** `http://<CT-IP>:8080/admin` öffnen und mit dem Admin-Passwort anmelden. Das Passwort lässt sich jederzeit in der UI unter **🔑 Passwort ändern** (mind. 12 Zeichen) ändern. Das Root-Passwort des Containers nur bei Bedarf nutzen (`pct enter <ID>` braucht es nicht).
4. **Inhalte einrichten:** Medien hochladen, Text-Slides anlegen, Playlist/Layout wählen, optional weitere Screens unter **🖥️ Screens** anlegen und auf den Tablets/TVs die Player-URL (oder den QR-Code) öffnen.
5. **Netzwerk & Absicherung:** Port `8080` nur im LAN/VPN erreichbar lassen (keine Portfreigabe ins Internet). Für Tablet-Kiosk: „Zum Home-Bildschirm hinzufügen“ (iOS/Android) oder `chromium --kiosk http://<CT-IP>:8080/player`. Für volle PWA-Installierbarkeit und Offline-App-Shell auf dem Handy ist HTTPS nötig (z. B. Caddy/nginx mit interner CA, gültigem Zertifikat oder Tailscale) – siehe **PWA & Offline**.
6. **Backup einrichten & testen:** Der Installer sichert mit `--backup` Medien, `config.json` und `.env` als `.tar.gz` auf den Proxmox-Host (`/root/signage-backups`). Zusätzlich regelmäßig `vzdump <CTID>` einplanen und **einmal eine Wiederherstellung proben** (Befehle zeigt `--backup` am Ende an). Eigene Backups auf ein zweites Ziel kopieren (3-2-1-Regel).
7. **Updates:** Regelmäßig denselben veröffentlichten Einzeiler mit `--update --id <CTID>` ausführen; vorher `--backup`. Das Update ersetzt Code, Templates und Static-Dateien, behält `config.json`, Medien und `.env`-Secret unverändert (Hash-Vergleich wird ausgegeben) und startet den Service neu. Danach `--status` und Login prüfen.
8. **Betrieb & Monitoring:** `--status` zeigt Container-Zustand, Service, IP und HTTP-Healthcheck (`GET /health`). Bei Problemen: `pct exec <ID> -- systemctl status signage`, `pct exec <ID> -- journalctl -u signage -n 100 --no-pager`, `pct exec <ID> -- ss -ltnp`. Einmal `pct reboot <ID>` testen (Autostart + Erreichbarkeit).
9. **Sicherheit regelmäßig prüfen:** Debian- und App-Updates über `--update`, starke individuelle Passwörter (mind. 12 Zeichen), keine Standard-Zugänge, Zugriff nur im LAN/VPN, Backups gegen Ransomware schützen (Offline-/Immutable-Ziel).
10. **Deinstallation / Datenlöschung:** `--uninstall --id <CTID> --yes` entfernt Container, Medien, Konfiguration und `.env` vollständig. Eigene Backups unter `/root/signage-backups` sowie Host-Snapshots separat prüfen/löschen. Die Web-UI selbst speichert keine personenbezogenen Daten außer den von Ihnen hochgeladenen Inhalten und Widget-Einstellungen.
11. **Rechtliches & Grenzen:** Lizenz, Drittkomponenten, optionale externe Dienste und Datenschutz-Kurzfassung siehe **Rechtliches**. Für öffentlichen oder gewerblichen Betrieb (Impressum, Datenschutzerklärung, AVV/TOM) ist der Betreiber verantwortlich.

---

## 🎮 Nutzung

### Admin-Oberfläche (`/admin`)

| Bereich | Funktion |
|---|---|
| **Upload-Zone** | Bilder/Videos per Drag & Drop oder Klick hochladen |
| **Medien-Galerie** | Alle Inhalte mit Vorschau; sortieren per Drag & Drop, ausblenden, löschen, Text-Slides bearbeiten |
| **✍️ Text-Slide erstellen** | Textmeldung mit Farbe, Icon und Vorlagen direkt im Admin erstellen |
| **⏰ Zeitplan** | Pro Element: Bereich, Wochentage, Uhrzeitfenster, Ablaufdatum |
| **🖥️ Layout** | Vollbild / Haupt+Ticker / Haupt+Seitenleiste / 2er-Split / 2×2-Raster |
| **Wiedergabe** | Anzeigedauer, Übergang, Shuffle, Uhr, Dateiname, Ken-Burns |
| **Player-Hintergrund** | Farbe/Hintergrundbild (Haupt- und Sekundärbereich) |
| **Öffnungszeiten** | Wochentage, Anzeigemodus (Banner / Slide / Aus), Live-Vorschau, Server-Zeit-Check |
| **Notfall-Override** | Text oder eigenes Bild/Video sofort auf allen Screens anzeigen/beenden |
| **🔑 Passwort ändern** | Neues Admin-Passwort (mind. 12 Zeichen) |

### Screens verwalten (`/admin/screens`)

1. Namen eingeben (z. B. „Speisekarte“), **+ Neuer Screen** anlegen.
2. QR-Code auf der Karte scannen oder Player-URL öffnen.
3. **✏️ Bearbeiten** öffnet den Screen-Editor: Playlist, Bereichszuordnung (Haupt/Sekundär/Feld 3/Feld 4), Layout, Dauer, Übergang, Shuffle, Uhr, Hintergrund.
4. **⧉ Duplizieren** kopiert Playlist & Einstellungen; **🗑️** löscht den Screen nach Bestätigung.
5. Der Live-Status (Online/Offline, zuletzt gesehen) aktualisiert sich alle 15 Sekunden.

Der Standard-Screen (`/player`) besteht unverändert weiter und nutzt die Top-Level-Einstellungen der Admin-Übersicht. Medien-Bibliothek, Zeitpläne, Text-Slides, Öffnungszeiten und Notfall-Override sind bewusst global über alle Screens hinweg.

### Player (`/player` & `/player/<screen-id>`)

- Vollbild-Slideshow mit Fade/Slide/Kein, Ken-Burns, optionaler Uhr/Dateiname, News-Ticker, Öffnungszeiten-Banner.
- **Kiosk-Modus:** Android/Desktop → Hinweis „Tippen für Kiosk-Modus“ aktiviert die Fullscreen-API; iOS → Teilen-Symbol → **„Zum Home-Bildschirm“**, dann vom Icon starten (Manifest + Icons vorbereitet).
- Dedizierter Signage-PC: `chromium --kiosk http://<server>:8080/player`.
- Lange Text-Slides werden automatisch an Zonengröße und Textlänge angepasst; der Player pollt alle 30 s, ohne laufende Slides neu zu starten (Shuffle-Reihenfolge bleibt stabil).

---

## 📶 PWA, Offline-Verhalten & HTTPS

Der Player ist als PWA vorbereitet:

- **Manifest** pro Screen (`/player/manifest.webmanifest` bzw. `/player/<id>/manifest.webmanifest`) mit `display: standalone`, `display_override: fullscreen`, Icons 192×192, 512×512 und maskable 512×512.
- **Apple-Touch-Icon 180×180**, Favicon, `viewport-fit=cover`, `theme-color` und Apple-Metas.
- **Service Worker** unter `/player/sw.js` (Scope `/player`): cached die Player-App-Shell + Icons + Manifest; `/api/player/next*` wird **nie** gecacht. Alte Caches werden versioniert aufgeräumt; `sw.js`/Manifest werden mit `no-cache` ausgeliefert.

**Verhalten ohne Netz (online-only, kein Fake-Offline):** Die Player-Shell lädt aus dem Cache und zeigt eine klare Meldung „⚠️ Keine Verbindung zum Signage-Server – erneuter Versuch läuft …“ statt einer weißen Seite. Sobald der Server wieder erreichbar ist, verschwindet die Meldung automatisch. Slides, Widgets, Notfallmeldungen und Admin-Funktionen benötigen immer den Server (keine veralteten Inhalte als „live“).

**Wichtig – Secure Context:** Service Worker und Chrome-Install-Prompt funktionieren nur über **HTTPS** oder **localhost**. `http://<CT-IP>:8080` im LAN ist kein Secure Context:

| Zugang | Manifest/Icons | „Zum Home-Bildschirm“ | Service Worker / Offline | Chrome-Install-Prompt |
|---|---|---|---|---|
| `http://<CT-IP>:8080` | ✅ | ✅ (iOS Web-Clip; Android Startverknüpfung) | ❌ | ❌ |
| `https://…` (Reverse-Proxy) oder `http://localhost:8080` (SSH-Tunnel) | ✅ | ✅ | ✅ | ✅ |

**Test über SSH-Tunnel:** `ssh -N -L 8080:<CT-IP>:8080 root@<PVE-Host>` → `http://localhost:8080/player` öffnen. Für echte HTTPS-Installierbarkeit im LAN einen Reverse-Proxy (Caddy/nginx mit interner CA oder Tailscale-Domain) im Container oder davor betreiben; das ist nicht Teil des Installers.

---

## 🔧 REST-API

Alle Admin-Endpunkte benötigen eine Login-Session (Cookie); Player-Endpunkte sind öffentlich.

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/health` | Healthcheck → `{"status":"ok"}` (HTTP 200) |
| `GET` | `/api/media` | Medienliste (ausgeblendete Dateien nur für Admins) |
| `POST` | `/api/upload` | Datei(en) hochladen (multipart/form-data, Feld `file`, optional `skip_playlist=1`) |
| `DELETE` | `/api/media/<id>` | Datei oder Text-Slide löschen (entfernt Referenzen aus Playlists/Screens/Notfall) |
| `POST` | `/api/text-slide` | Text-Slide erstellen (`text`, `bg_color`, `text_color`, `icon`) |
| `PUT` | `/api/text-slide/<id>` | Text-Slide bearbeiten |
| `PUT` | `/api/emergency` | Notfall-Override aktivieren (`text` oder `media`) |
| `DELETE` | `/api/emergency` | Notfall-Override beenden |
| `PUT` | `/api/opening-hours` | Öffnungszeiten (`enabled`, `hours`, `display_mode`: `banner`\|`slide`\|`off`) |
| `PUT` | `/api/widgets/weather` | Wetter-Widget (`enabled`, `latitude`, `longitude`, `location_name`, `unit`) |
| `PUT` | `/api/widgets/countdown` | Countdown (`enabled`, `target_datetime`, `label`) |
| `PUT` | `/api/widgets/transit` | ÖPNV (`enabled`, `base_url`, `station_id`, `station_name`, `max_results`) |
| `GET` | `/api/widgets/transit/search?q=…&base_url=…` | Haltestellensuche |
| `PUT` | `/api/widgets/qr` | QR-Code-Slide (`enabled`, `url`, `label`, Farben) |
| `PUT` | `/api/widgets/rss-ticker` | News-Ticker (`enabled`, `feed_url`, `custom_text`, `speed`, Farben) |
| `GET` | `/api/playlist` | Konfiguration + Medien des Standard-Screens (ohne Passwort-Hash) |
| `PUT` | `/api/playlist` | Einstellungen des Standard-Screens aktualisieren (`playlist`, `layout`, `display_duration`, `transition`, `shuffle`, `show_clock`, `show_filename`, `ken_burns`, `hidden_items`, Hintergrund, `admin_password` ≥ 12 Zeichen) |
| `GET` | `/api/player/next` · `/api/player/next/<id>` | Aktuelle Slides + Einstellungen für den Player |
| `GET` | `/api/screens` | Alle Screens (Name, URL, Online-Status, Elementanzahl, Layout) |
| `POST` | `/api/screens` | Neuen Screen anlegen (`{"name": "..."}`) |
| `PUT` | `/api/screens/<id>` | Screen-Einstellungen/Playlist aktualisieren |
| `DELETE` | `/api/screens/<id>` | Screen löschen |
| `POST` | `/api/screens/<id>/duplicate` | Screen inkl. Playlist & Einstellungen kopieren |
| `GET` | `/api/screens/<id>/qr.png` | QR-Code mit der Player-URL (PNG) |
| `PUT` | `/api/screens/<id>/zone/<key>` | Bereich (`main`\|`secondary`\|`third`\|`fourth`) eines Elements für diesen Screen setzen |
| `PUT`/`DELETE` | `/api/schedule/<key>` | Zeitplan/Ablaufdatum/Bereich (`zone`) setzen oder entfernen |
| `GET` | `/api/status` · `/api/status/<id>` | Zuletzt-online-Status + Server-Zeit (Admin) |

Ungültige Eingaben liefern `{"status":"error","message":"…"}` mit HTTP 400/404; API-Fehler sind immer JSON, Browser-Seiten bekommen eine freundliche Fehlerseite.

---

## 🧩 Widgets

Unter **`/admin/widgets`** lassen sich alle Widgets einzeln aktivieren. Wetter, Countdown, ÖPNV und QR-Code erscheinen danach als normale Slides in der Medien-Bibliothek. Der News-Ticker läuft permanent als Laufband am unteren Rand auf allen Screens.

| Widget | Datenquelle | Hinweise |
|---|---|---|
| ☀️ Wetter | [Open-Meteo](https://open-meteo.com/) (kostenlos, kein API-Key) | Koordinaten eintragen, Aktualisierung alle 30 Min.; nur aktiv, wenn eingeschaltet |
| ⏳ Countdown | rein lokal berechnet | Ziel-Datum/Uhrzeit + Beschriftung |
| 🚌 ÖPNV-Abfahrten | [transport.rest](https://transport.rest/)-kompatible API (`https://…`, Basis-URL konfigurierbar) | Default `https://v6.db.transport.rest` kann unzuverlässig sein; regionale Instanz z. B. `https://v6.vbb.transport.rest` eintragen. Haltestelle per Namenssuche wählen |
| 📱 QR-Code | lokal generiert (`qrcode`-Paket) | Link + optionale Beschriftung + Farben, z. B. Bewertungen, Speisekarte, WLAN |
| 📰 News-Ticker | eigener Text und/oder RSS-/Atom-Feed | Laufband unten auf allen Screens, Geschwindigkeit 15–300 s |
| 🕐 Öffnungszeiten | Wochentage + Zeitfenster | Banner, Slide oder aus; Zeitfenster über Mitternacht werden unterstützt |

Alle externen Abrufe sind fehlertolerant: schlägt ein Abruf fehl, wird der Slide übersprungen bzw. der letzte vorhandene Stand genutzt – der Player läuft weiter. Es werden **keine** Daten an Dritte gesendet, außer den vom Admin konfigurierten Abrufen (Koordinaten an Open-Meteo, Haltestellen-ID an die gewählte ÖPNV-API, Feed-URL an den RSS-Server).

## 🎨 Design-Richtlinien für Inhalte

Damit Bilder/Videos auf dem Screen gut aussehen, gibt es einen eigenen Leitfaden – auch ohne technisches Vorwissen:

👉 **[DESIGN-GUIDE.md](DESIGN-GUIDE.md)**

Kurzfassung: Querformat `1920 × 1080 px`, Hochformat `1080 × 1920 px`. Der Player beschneidet Bilder nie (Balken statt Beschnitt); Hintergrundfarbe/-bild kaschiert Ränder.

**Demo-Inhalte & eigene Motive:** Weder Installer noch Repo erzeugen fertige Demo-Kampagnen oder Design-Vorlagen. Die zwei Platzhalter-Motive aus `harness/seed_demo.py` (Tageskarte + Getränkekarte) sind nur für UI-Tests und das Vorschaubild da. Für eigene Inhalte – auch für aussagekräftige Demos – Motive mit **KI-Tools** (z. B. ChatGPT/DALL·E, Adobe Firefly, Midjourney, Ideogram) oder **Canva** gestalten, im Zielformat exportieren und im Admin hochladen. Lieber wenige, große, klare Motive als viele kleine Kacheln.

---

## 🗂️ Projekt-Struktur

```
MultiScreenSignage/
├── LICENSE                     ← MIT-Lizenz
├── README.md                   ← Diese Datei
├── DESIGN-GUIDE.md             ← Design-Richtlinien für Content-Ersteller
├── install-signage.sh          ← Proxmox-VE-Installer (Ziel des Einzeilers)
├── deploy/
│   └── signage.service         ← systemd-Unit (Quelle der Wahrheit)
├── docs/
│   ├── preview.png             ← Vorschaubild der echten Web-UI (1440×900)
│   └── preview-mobile.png      ← Mobile Ansicht (390×844)
├── harness/
│   ├── mock-pve-harness.sh     ← Installer-Tests mit gefaktem pct/pvesm/pveam (75 Checks)
│   ├── seed_demo.py            ← wenige Platzhalter-Motive für UI-Tests/Vorschaubild (kein Design-Ersatz)
│   └── ui_check.py             ← Playwright-Check: Mobile/Desktop/PWA/Offline/Server-Uhr
├── tests/
│   ├── conftest.py
│   └── test_app.py             ← 46 Regressionstests (pytest)
└── signage-app/
    ├── app.py                  ← Flask-Einstieg (App-Factory, Header, Fehlerseiten)
    ├── config_store.py         ← Defaults, Config-Transaktionen, Layouts/Zonen, Zeitpläne, Öffnungszeiten, Validierung
    ├── media.py                ← Uploads, Dateinamen, Bildkomprimierung, Medienliste
    ├── widgets.py              ← Wetter, Countdown, ÖPNV, QR, RSS-Ticker
    ├── auth.py                 ← Login-Lockout, Session-Dekoratoren, Redirect-Schutz
    ├── state.py                ← In-Memory „zuletzt online“-Status
    ├── web.py                  ← Login, Admin-Seiten, Player, Manifest, Service Worker, Medien
    ├── api.py                  ← JSON-API (Medien, Screens, Playlist, Widgets, Player-Daten)
    ├── requirements.txt
    ├── static/                 ← app.css, style.css, sw.js, Icons (192/512/maskable/180), …
    └── templates/              ← admin*.html, player.html, login.html, error.html
```

### Aufbau & Erweiterung

- **Konfiguration ist Single Source of Truth:** `config_store.DEFAULT_CONFIG` + `SCREEN_FIELDS` + `VALID_LAYOUTS`/`VALID_ZONES`/`LAYOUT_ALLOWED_ZONES` zentral in `config_store.py`. Neue Screen-Felder werden dort und in `SCREEN_FIELDS` ergänzt; API-Validierung in `api.py` und UI entsprechend.
- **Neues Widget:** Pseudo-ID in `config_store.py` (bei `WIDGET_PSEUDO_IDS`), Builder-Funktion in `widgets.py`, Einbindung in `get_media_files()` (`media.py`), `valid_pseudo_ids()` (`config_store.py`), `api_player_next()` (`api.py`), PUT-Endpunkt + `ensure_section` in `api.py` und Karte in `admin_widgets.html`.
- **Neue Seite/Route:** Blueprint `web` in `web.py` (HTML) oder `api` in `api.py` (JSON) ergänzen, Template in `templates/` (gemeinsame Styles aus `static/app.css` nutzen, `url_for('static', …)`), Auth-Dekorator `login_required`/`api_login_required` verwenden.
- **Datenmodell-Migrationen:** `load_config()` merged fehlende Unterfelder automatisch aus `DEFAULT_CONFIG` (alte `config.json` bleibt gültig); neue Defaults dort ergänzen statt ad-hoc im Code.
- **Tests/Build ausführen:**
  ```bash
  python3 -m pytest                             # 46 Regressionstests (isolierter Datenordner)
  bash harness/mock-pve-harness.sh              # 75 Installer-Checks ohne Proxmox
  bash -n install-signage.sh && shellcheck -S warning install-signage.sh
  python3 -m py_compile signage-app/*.py harness/*.py
  # UI/PWA/Offline-Check gegen laufende Instanz:
  SIGNAGE_DATA_DIR=/tmp/signage-demo python3 harness/seed_demo.py
  SIGNAGE_DATA_DIR=/tmp/signage-demo SIGNAGE_HOST=127.0.0.1 SIGNAGE_PORT=8099 SIGNAGE_SECRET=dev python3 signage-app/app.py &
  python3 harness/ui_check.py --base-url http://127.0.0.1:8099 --password DemoPasswort1234
  ```
- **Konventionen:** Deutsch in UI/Fehlermeldungen/Kommentaren („Warum“, nicht „Was“), kleine fokussierte Funktionen, Validierung an jeder API-Grenze, `valid_color`/`clamp_int`/`parse_hhmm` statt Magic Values, keine externen CDNs/Fonts. Bugfixes bekommen einen Test in `tests/test_app.py`; Installer-Änderungen einen Case im Mock-Harness.

---

## 🧪 Lokale Entwicklung (ohne Proxmox)

```bash
cd signage-app
pip install -r requirements.txt
SIGNAGE_ADMIN_PASSWORD='MeinLokalesPasswort12' SIGNAGE_SECRET=dev python3 app.py
# → http://localhost:8080/admin (Anmeldung mit dem gesetzten Passwort)
```

Ohne `SIGNAGE_ADMIN_PASSWORD` (und ohne vorhandenen Hash in `config.json`) ist der Login gesperrt und die Login-Seite zeigt einen Hinweis – es gibt bewusst kein Default-Passwort. `SIGNAGE_DATA_DIR` verlegt `config.json` + `media/` in einen anderen Ordner (z. B. für Tests).

---

## ✅ Tests & Live-Nachweis

**Real auf Proxmox VE 9.1.1 getestet (2026-12-31, ProxSmartHome 10.120.1.11, Commit `f764458`):**

- Frischer Install über den veröffentlichten Einzeiler (`raw.githubusercontent.com/…/install-signage.sh`) → Exit 0
- CT `109` `signage` @ `10.120.1.117:8080`, unprivileged, `onboot: 1`, `features: nesting=1,keyctl=1`, 1 vCPU / 1024 MB / 8 GB, Storage `local` (Thin-Pool `local-lvm` hatte nicht genug Reserve → automatischer Fallback auf `dir`-Storage)
- Dienstuser `signage`; `config.json` und `.env` = `signage:signage 600`; Service `active`; Waitress lauscht auf `0.0.0.0:8080`
- `GET /health` = `200`, `/player` = `200`, `/admin` = `302` (Login), Manifest = `200 application/manifest+json`, `sw.js` + Icons = `200`
- Login mit dem im Installer gesetzten Admin-Passwort verifiziert (auch nach Update/Reboot)
- Reboot-Test (`pct reboot 109`): Service wieder `active`, HTTP `200`, IP unverändert, `onboot: 1`
- Update-Test (`--update --id 109` über denselben veröffentlichten Einzeiler): Exit 0, `config.json`-SHA-256 vorher/nachher identisch (`9fb0d137f1a4…`), Service + HTTP grün
- `--status` (Exit 0, Service active, HTTP 200) und `--backup` (Exit 0, `/root/signage-backups/signage-109-20261231-132042.tar.gz`, 124 KB, Restore-Inhalt geprüft) getestet
- UI-Check (Playwright) lokal **88/88** (inkl. Server-Uhr, Zeitzone, Öffnungszeiten-Vorschau) und gegen die Live-Instanz über `http://localhost:18080` (SSH-Tunnel, 80/80; die Server-Uhr-Checks wurden live separat bestätigt): Mobile 320–430 px + Desktop 768–1920 px ohne horizontales Scrollen/Überläufer, Eingaben ≥ 16 px, Touch-Ziele ≥ 38–40 px, `:focus-visible` sichtbar, keine JS-/Konsolenfehler
- PWA: Manifest, Icons 192/512/maskable, apple-touch-icon 180×180, Meta-Tags, Service Worker `ready`, Cache ohne `/api/`-Einträge; Offline-Test (`set_offline(True)`): Player-Shell lädt + klare Meldung „Keine Verbindung“, nach `set_offline(False)` erholt sich der Player automatisch; LAN-HTTP schränkt SW/Install-Prompt wie dokumentiert ein
- Vorschaubild: `docs/preview.png` (1440×900) + `docs/preview-mobile.png` (390×844) von der echten UI mit den zwei neu gestalteten Demo-Motiven (Tageskarte, Getränkekarte) + Text-Slide aufgenommen
- Hinweis: Die Live-Instanz diente mit wenigen Platzhalter-Motiven (Tageskarte, Getränkekarte, Text-Slide; Screen „Speisekarte“) als Demo; das Admin-Passwort wurde bei der Installation gesetzt und steht nicht im Repo.

---

## 🛡️ Sicherheitshinweis

- Vor Installation/Update einen Snapshot bzw. ein Backup der bestehenden CTs/VMs und der Proxmox-Konfiguration anlegen.
- Port `8080` nur im LAN/VPN erreichbar lassen; keine pauschale Freigabe ins Internet.
- Admin-Passwort mindestens 12 Zeichen; das Root-Passwort des Containers nur bei Bedarf nutzen. Beide werden nur einmal am Ende der Installation angezeigt und nicht geloggt.
- Der Installer verwendet kein Standard-Passwort. `admin/admin` o. ä. existieren nicht.
- Backups enthalten `config.json` (Passwort-Hash) und `.env` (Session-Secret) – entsprechend geschützt aufbewahren.

---

## ⚠️ Bekannte Stolpersteine

| Thema | Hinweis |
|---|---|
| Zeitzone | Frische Debian-Container laufen oft auf UTC. Der Installer setzt `--timezone host` (oder `--timezone Europe/Berlin`). Die Admin-UI zeigt die Server-Zeit unter „Öffnungszeiten“; bei Abweichung `pct set <ID> --timezone host` und Container neu starten. |
| ÖPNV-API | `v6.db.transport.rest` ist laut eigener Doku unzuverlässig – bei fehlenden Abfahrten regionale Instanz (z. B. `https://v6.vbb.transport.rest`) als Basis-URL eintragen. |
| PWA/Offline im LAN | Service Worker + Chrome-Install-Prompt brauchen HTTPS oder `localhost`; `http://<CT-IP>:8080` liefert Manifest/Icons und iOS-Web-Clip, aber keine Offline-App-Shell. Siehe **PWA & Offline**. |
| Verbindung nach Server-Neustart | Player-URLs sind zustandslos; nach Server-Neustart verbindet sich der Player innerhalb von 30 s automatisch (Status im Admin wird „online“). |
| Upload-Limit | Max. 500 MB pro Datei; Disk-Größe des CT entsprechend wählen (`pct resize <ID> rootfs +2G`). |
| App-Update | Nach `--update` den Browser einmal neu laden (Static-Assets/Service Worker werden versioniert ausgeliefert). |

---

## 💡 FAQ

**Brauche ich eine Internetverbindung zum Betreiben?**
Nur für Installation (Paket-Download) und optional für Wetter/ÖPNV/RSS. Bilder, Videos, Playlists, Screens, Zeitpläne und QR-Code funktionieren komplett lokal.

**Kann ich mehrere Player gleichzeitig bespielen?**
Ja: mehrere Geräte können dieselbe Player-URL öffnen (synchroner Inhalt) oder Sie legen unter **🖥️ Screens** unabhängige Screens mit eigener Playlist an. Änderungen übernimmt der Player spätestens nach 30 Sekunden (im Admin-Status sichtbar).

**Welche Formate werden unterstützt?**
Bilder: JPG, PNG, GIF, WebP, BMP. Videos: MP4 (empfohlen), WebM, MOV.

**Wie ändere ich das Admin-Passwort?**
Im Admin unter **🔑 Passwort ändern** (mind. 12 Zeichen). Beim `--update` bleibt es unverändert.

**Läuft das auch ohne Proxmox?**
Ja – die Web-App ist reines Python/Flask und läuft auf jedem Linux-Server, Raspberry Pi oder im Docker-Container. Der Installer ist auf Proxmox VE optimiert.

---

## 📜 Rechtliches

- **Lizenz:** MIT – siehe [LICENSE](LICENSE). Urheber: © 2026 HatchetMan111. Das Projekt ist eine Weiterentwicklung von [proxmox-signage](https://github.com/HatchetMan111/proxmox-signage) (MIT).
- **Drittkomponenten:** Flask (BSD-3-Clause), Werkzeug (BSD-3-Clause), Waitress (ZPL 2.1), Pillow (MIT-CMU), qrcode (BSD-3-Clause), python-multipart (Apache-2.0). Systempakete (Python, Debian) unterliegen deren Lizenzen. Es werden keine fremden Marken/Logos verwendet; alle Icons/Grafiken sind Teil dieses Projekts.
- **Keine Telemetrie, keine Tracker, keine externen CDNs/Schriften:** Alle Styles, Scripts, Fonts (Systemfonts) und Icons kommen lokal aus dem Container. Es gibt keine Analytics, keine Update-Checks nach Hause und keine Cookies außer dem technisch notwendigen Session-Cookie (HttpOnly, SameSite=Lax).
- **Datenschutz (Kurzfassung):** Gespeichert werden ausschließlich die von Ihnen hochgeladenen Medien, Text-Slides, Screens/Playlists und Widget-Einstellungen unter `/opt/signage` im Container (sowie Backups unter `/root/signage-backups`, wenn Sie `--backup` nutzen). Es werden keine personenbezogenen Daten über die App erhoben. Optionale externe Dienste sind standardmäßig **aus** und werden nur auf Ihre Konfiguration hin angefragt: Open-Meteo (Koordinaten), transport.rest-kompatible API (Haltestellen-ID), RSS-Feed-URL. Löschung vollständig über `--uninstall --yes`; eigene Backups/Snapshots separat löschen.
- **Betrieb & Haftung:** Nur im eigenen Netz/VPN betreiben. Öffentliche oder gewerbliche Bereitstellung (Impressum, Datenschutzerklärung, AVV/TOM) liegt in der Verantwortung des Betreibers. Die Software wird ohne Gewähr bereitgestellt; Nutzung auf eigene Verantwortung. Keine Rechtsberatung.
