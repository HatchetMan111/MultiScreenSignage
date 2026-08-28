# 🖼️ MultiScreenSignage

> **Schlanker Digital-Signage-Server** für Proxmox LXC – jetzt mit **Multi-Screen-Support**.  
> Bilder & Videos hochladen – auf beliebig vielen Tablets/Smart-TVs anzeigen, jeder Screen mit eigener Playlist.  
> **Keine Cloud, keine Abos, kein Vendor-Lock-in.**

Dies ist eine Weiterentwicklung von [proxmox-signage](https://github.com/HatchetMan111/proxmox-signage): dieselbe schlanke Basis, aber statt einer einzigen globalen Playlist für den ganzen Server kann jetzt **jeder Bildschirm unabhängig** bespielt werden – vergleichbar mit dem, was kommerzielle Cloud-Lösungen wie Yodeck bieten, nur lokal und kostenlos.

[![MIT License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Supports aarch64 Architecture](https://img.shields.io/badge/aarch64-yes-green.svg)]()
[![Supports amd64 Architecture](https://img.shields.io/badge/amd64-yes-green.svg)]()

---

## 📺 Use-Case

Du betreibst ein **kleines Unternehmen** (Café, Laden, Friseur, Praxis) und willst:

- **Werbung / Angebote** auf einem Tablet oder Smart-TV zeigen?
- **Produktbilder** oder **kurze Videos** präsentieren?
- Den Content **einfach selbst aktualisieren** – ohne Agentur, ohne teure Software?

**Dann ist dieses Projekt genau richtig.** Ein Einzeiler auf deinem Proxmox-Server, und du hast einen eigenen Digital-Signage-Server – komplett lokal und DSGVO-konform. Keine Lizenzgebühren, kein Abo – das spart im Schnitt **rund 500 € im Jahr**.

Wir helfen dir, deinen Laden mit verschiedenen Lösungen ins 21. Jahrhundert zu bringen – dieses Projekt ist der Anfang davon.

---

## ✨ Features

| Feature | Beschreibung |
|---|---|
| 📤 **Drag-&-Drop-Upload** | Bilder (JPG, PNG, GIF, WebP) & Videos (MP4, WebM, MOV) per Admin-UI |
| 📋 **Playlist-Editor** | Reihenfolge per Drag&Drop, Dauer pro Bild, Shuffle-Modus |
| ✍️ **Text-Slides** | Schnelle Textmeldungen ("Heute geschlossen") direkt im Admin erstellen – ohne Canva/Design-Tool |
| ⏰ **Zeitsteuerung** | Wochentage & Uhrzeitfenster pro Element (z. B. Frühstückskarte nur Mo–Fr 7–11 Uhr) |
| 📅 **Ablaufdatum** | Zeitlich befristete Inhalte fallen automatisch aus der Wiedergabe, sobald abgelaufen |
| 🎬 **Fullscreen-Player** | Automatische Slideshow mit Überblend-Effekten (Fade / Slide) |
| 🎞️ **Ken-Burns-Effekt** | Optionales sanftes Zoomen bei Standbildern für mehr Lebendigkeit |
| 🖥️ **Split-Screen-Layouts** | Bildschirm in Bereiche teilen (Haupt + Ticker/Seitenleiste/2er-Split), jeder Bereich mit eigener unabhängiger Wiedergabe |
| 🟢 **Live-Status** | Admin zeigt, ob der Player gerade online ist, plus Warnhinweis, falls gerade nichts angezeigt wird (z. B. wegen Zeitplan) |
| 🚨 **Notfall-Override** | Ein Klick überschreibt sofort ALLES mit Text ODER einem eigenen hochgeladenen Bild/Video (z. B. ein in Canva gestaltetes Schild), unabhängig von Playlist/Layout/Zeitplänen – gilt für **alle** Screens gleichzeitig |
| 🖥️🖥️ **Multi-Screen** | Beliebig viele unabhängige Screens von einem Server aus verwalten – jeder mit eigener Playlist, eigenem Layout, eigenen Wiedergabe-Einstellungen. Medien-Bibliothek, Zeitpläne und Notfall-Alarm bleiben zentral geteilt. **Screens-Dashboard** mit Live-Online-Status, QR-Code zum Verbinden von Tablets und 1-Klick-Duplizieren |
| 🖼️🖼️ **2×2-Raster-Layout** | Ein Bildschirm, vier völlig unabhängige Bereiche (z. B. Speisekarte + Getränke + Aktionen + News gleichzeitig) – jedes Raster-Feld mit eigener Playlist, eigener Dauer, eigenem Zeitplan |
| 📱 **Kiosk-Modus ohne Zusatz-App** | Adressleiste/Browser-UI komplett ausblenden – per Tap-to-Fullscreen (Android/Desktop) oder "Zum Home-Bildschirm hinzufügen" (iOS/Android). Keine kostenpflichtige Kiosk-App wie Fully Kiosk Browser nötig |
| 🧩 **5 optionale Widgets** | Wetter, Countdown, ÖPNV-Abfahrten, QR-Code-Slide, News-Ticker – jedes einzeln über `/admin/widgets` zu- und abschaltbar, siehe eigener Abschnitt unten |
| 🕐 **Öffnungszeiten-Widget** | Zeigt automatisch "Geöffnet bis X Uhr" bzw. "Geschlossen" – als Banner, rotierendes Element oder ganz deaktiviert |
| 📋 **Schnellvorlagen** | Vorausgefüllte Text-Slide-Vorlagen für die häufigsten Fälle (geschlossen, gleich zurück, Sonderangebot) |
| 🖼️ **Automatische Bildkomprimierung** | Zu große Uploads werden automatisch auf eine sinnvolle Auflösung verkleinert (max. 2560px), spart Speicherplatz |
| 📺 **Jeder Browser** | Läuft auf Tablet, Smart-TV, Handy, Laptop – kein App-Store nötig |
| 🕐 **Live-Uhr** | Optional: Datum + Uhrzeit im Player |
| 🔧 **REST-API** | Alles programmierbar – für Automationen & eigene Tools |
| 🐧 **Proxmox LXC** | Minimaler Container (128–256 MB RAM, 1 CPU, 2 GB Disk) |
| 🚀 **Ein-Befehl-Install** | `bash <(curl -s ...)` auf deinem Proxmox-Host – fertig |

---

## 🚀 Quick Start

### 1. Auf Proxmox installieren (als root)

```bash
bash <(curl -s https://raw.githubusercontent.com/HatchetMan111/MultiScreenSignage/main/install-signage.sh)
```

Nach ca. **2 Minuten** erhältst du zwei URLs:

```
Admin:  http://192.168.x.y:8080/admin
Player: http://192.168.x.y:8080/player
```

### 2. Medien hochladen

👉 **Admin-URL** im Browser öffnen → Bilder/Videos per Drag & Drop in die Upload-Zone ziehen.

> 💡 Tipp: Bevor du Inhalte gestaltest (z. B. in Canva) – kurz den **[Design-Guide](DESIGN-GUIDE.md)** checken, damit Auflösung & Format zum Bildschirm passen.

![Admin-UI Screenshot](https://via.placeholder.com/800x450/1a1a2e/ffffff?text=Admin-Oberflaeche)

### 3. Auf dem Tablet / TV anzeigen

👉 **Player-URL** auf dem Tablet (oder Smart-TV im Browser) öffnen → **Vollbild** → fertig.

Tipp für Android-Tablets: [Fully Kiosk Browser](https://www.fully-kiosk.com/) oder den integrierten Browser im Kiosk-Modus nutzen.

---

## 📦 Manuelle Installation

```bash
# 1. Repository klonen
git clone https://github.com/HatchetMan111/MultiScreenSignage.git
cd MultiScreenSignage

# 2. Installations-Script ausführen
chmod +x install-signage.sh
sudo bash install-signage.sh

# Mit eigenen Optionen:
sudo bash install-signage.sh --id 220 --memory 512 --ip 192.168.1.100/24
```

### Optionen für `install-signage.sh`

| Argument | Default | Beschreibung |
|---|---|---|
| `--id` | `210` | LXC-Container-ID |
| `--hostname` | `signage` | Hostname des Containers |
| `--memory` | `256` | RAM in MB |
| `--storage` | `local-lvm` | Proxmox Storage-Pool |
| `--rootfs` | `2` | RootFS-Größe in GB |
| `--cores` | `1` | CPU-Kerne |
| `--ip` | `dhcp` | Statische IP (z. B. `192.168.1.100/24`) oder DHCP |
| `--password` | `signage` | Root-Passwort des Containers |
| `--bridge` | `vmbr0` | Netzwerk-Bridge |
| `--help` | – | Hilfe anzeigen |

---

## 🎮 Nutzung

### Admin-Oberfläche (`/admin`)

| Bereich | Funktion |
|---|---|
| **Upload-Zone** | Bilder/Videos per Drag & Drop oder Klick hochladen |
| **Text-Slide erstellen** | Textmeldung mit Farbe & Icon direkt erzeugen, ohne externes Tool |
| **Medien-Galerie** | Alle Inhalte mit Vorschau, Sortieren per Drag&Drop |
| **⏰ Zeitplan** | Pro Element: Wochentage, Uhrzeitfenster, Ablaufdatum, Bereich (bei Split-Layouts) festlegen |
| **🖥️ Layout** | Vollbild / Haupt+Ticker / Haupt+Seitenleiste / 2er-Split / **2×2-Raster** per Klick wählen |
| **Einstellungen** | Anzeigedauer, Übergangseffekt, Shuffle, Uhr, Ken-Burns-Effekt |
| **Player-URL** | Wird automatisch angezeigt – einfach kopieren |

### Screens verwalten (`/admin/screens`)

Über den Reiter **🖥️ Screens** im Admin-Panel (Link oben rechts) legst du beliebig viele zusätzliche Bildschirme an – z. B. für ein Restaurant: **Speisekarte**, **Getränkekarte**, **Aktionskarte** auf drei Tablets über der Theke:

1. Namen eingeben (z. B. "Speisekarte"), auf **+ Neuer Screen** klicken
2. **QR-Code auf dem Card** mit der Tablet-Kamera scannen – der Player öffnet sich direkt, ganz ohne URL-Abtippen (oder die angezeigte Player-URL manuell öffnen)
3. Auf **✏️ Bearbeiten** klicken, um diesem Screen eigene Medien, ein eigenes Layout und eigene Wiedergabe-Einstellungen zuzuweisen
4. **⧉ Duplizieren** erzeugt einen neuen Screen mit identischer Playlist und identischen Einstellungen – ideal, wenn zwei Bildschirme nebeneinander fast dasselbe zeigen sollen
5. Der **Live-Status** (Online/Offline, zuletzt gesehen) aktualisiert sich alle 15 Sekunden automatisch

Dein bisheriger Standard-Screen (`/player`) bleibt dabei unverändert bestehen und funktioniert genau wie zuvor – Multi-Screen ist ein rein additives Feature, keine bestehende Installation muss migriert werden.

**Layouts pro Screen:** Vollbild, Haupt+Ticker, Haupt+Seitenleiste, 2er-Split und **2×2-Raster**. Das 2×2-Raster teilt einen Bildschirm in vier völlig unabhängige Bereiche (Haupt, Feld 2 oben rechts, Feld 3 unten links, Feld 4 unten rechts) – jedes Feld bekommt im Screen-Editor oder per Drag&Drop in der Haupt-Bibliothek seine eigene Medien-Zuteilung, z. B. Speisekarte, Getränke, Wochenaktion und News-Ticker-Videos gleichzeitig.

**Bewusst geteilt über alle Screens hinweg** (nicht pro Screen individuell): Medien-Bibliothek, Zeitpläne (`⏰`), Text-Slides, Öffnungszeiten-Widget und Notfall-Override. Ein Notfall-Alarm erreicht also immer *alle* Bildschirme gleichzeitig.

### Player (`/player`)

**Kiosk-Modus (Adressleiste ausblenden) – ganz ohne kostenpflichtige App:**

- **Android / Desktop:** Beim ersten Öffnen erscheint kurz "Tippen für Kiosk-Modus" – einmal antippen aktiviert die Fullscreen-API des Browsers, die Adressleiste verschwindet komplett. Bleibt aktiv, bis das Gerät neu startet oder der Browser den Vollbildmodus von sich aus beendet (dann erscheint der Hinweis erneut).
- **iOS (iPhone/iPad):** Safari erlaubt keine Fullscreen-API für normale Webseiten. Stattdessen: Teilen-Symbol antippen → **"Zum Home-Bildschirm"** → das dort erzeugte Icon öffnen. Die Seite startet dann komplett ohne Browser-Chrome (Web-App-Manifest ist bereits vorbereitet).
- **Dedizierter Signage-PC/Mini-PC statt Tablet:** Für den wirklich kompromisslosen Fall (z. B. ein am TV angeschlossener Raspberry Pi) lässt sich Chromium direkt mit `--kiosk http://<server>:8080/player` starten – das ist Betriebssystem-Ebene, keine Kauf-App nötig, siehe [Chromium-Kiosk-Flags](https://peter.sh/experiments/chromium-command-line-switches/#kiosk).

- Vollbild-Slideshow mit CSS-Übergängen (Fade / Slide)
- Videos werden automatisch abgespielt und nahtlos eingebunden
- Text-Slides und zeitlich gesteuerte Inhalte werden automatisch berücksichtigt
- Live-Uhr (optional) unten rechts
- Läuft auf **jedem** Gerät mit modernem Browser

### REST-API

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/api/media` | Alle Medien abrufen |
| `POST` | `/api/upload` | Datei hochladen (multipart/form-data) |
| `DELETE` | `/api/media/<id>` | Datei oder Text-Slide löschen |
| `POST` | `/api/text-slide` | Text-Slide erstellen |
| `PUT` | `/api/text-slide/<id>` | Text-Slide bearbeiten |
| `PUT` | `/api/schedule/<id>` | Zeitplan/Ablaufdatum/Bereich (`zone: "main"\|"secondary"`) setzen |
| `DELETE` | `/api/schedule/<id>` | Zeitplan entfernen |
| `POST` | `/api/emergency` | Notfall-Override aktivieren |
| `DELETE` | `/api/emergency` | Notfall-Override beenden |
| `PUT` | `/api/opening-hours` | Öffnungszeiten-Widget konfigurieren |
| `GET` | `/api/playlist` | Aktuelle Playlist + Config abrufen (Standard-Screen) |
| `PUT` | `/api/playlist` | Config des Standard-Screens aktualisieren (JSON) |
| `GET` | `/api/player/next` | Nächste Medien-Items für den Standard-Screen (für Player-JS) |
| `GET` | `/api/screens` | Alle Screens auflisten (Name, Player-URL, Online-Status) |
| `POST` | `/api/screens` | Neuen Screen anlegen (`{"name": "..."}`) |
| `PUT` | `/api/screens/<id>` | Playlist/Layout/Einstellungen eines Screens aktualisieren |
| `DELETE` | `/api/screens/<id>` | Screen löschen |
| `POST` | `/api/screens/<id>/duplicate` | Screen inkl. Playlist & Einstellungen kopieren |
| `GET` | `/api/screens/<id>/qr.png` | QR-Code mit der Player-URL des Screens (PNG) |
| `PUT` | `/api/screens/<id>/zone/<key>` | Bereich (`main`\|`secondary`\|`third`\|`fourth`) eines Elements für diesen Screen setzen |
| `GET` | `/api/player/next/<id>` | Nächste Medien-Items für einen benannten Screen (für Player-JS) |

---

## 🧩 Widgets

Unter **`/admin/widgets`** lassen sich 5 zusätzliche Anzeige-Elemente einzeln aktivieren. Vier davon (Wetter, Countdown, ÖPNV, QR-Code) erscheinen danach als ganz normale Slides in der Medien-Bibliothek und lassen sich wie jedes andere Element in eine Playlist einfügen, zeitplanen oder einem Bereich (Haupt/Sekundär) zuweisen. Der News-Ticker ist die Ausnahme: er läuft permanent als Laufband am unteren Bildrand auf allen Screens, unabhängig von der Playlist.

| Widget | Datenquelle | Hinweise |
|---|---|---|
| ☀️ Wetter | [Open-Meteo](https://open-meteo.com/) (kostenlos, kein API-Key) | Koordinaten des Standorts eintragen, aktualisiert intern alle 30 Min. |
| ⏳ Countdown | – (rein lokal berechnet) | Ziel-Datum/Uhrzeit + Beschriftung frei wählbar |
| 🚌 ÖPNV-Abfahrten | [transport.rest](https://transport.rest/)-kompatible API | **Wichtig:** Die deutschlandweite Default-API (`v6.db.transport.rest`) weist in ihrer eigenen Dokumentation darauf hin, dass ihr Backend aktuell unzuverlässig sein kann. Falls für deinen Ort keine Abfahrten erscheinen, in den Widget-Einstellungen eine regionale Instanz eintragen (z. B. `v6.vbb.transport.rest` für Berlin/Brandenburg) – such nach "&lt;deine Region&gt; transport.rest". Haltestelle direkt im Admin-Panel per Namenssuche finden. |
| 📱 QR-Code | – (lokal generiert, Python-Paket `qrcode`) | Link + optionale Beschriftung eintragen, z. B. für Bewertungen, Speisekarte online oder WLAN-Zugang |
| 📰 News-Ticker | Beliebiger RSS-/Atom-Feed und/oder eigener Text | Laufband unten, Geschwindigkeit einstellbar, läuft auf allen Screens gleichzeitig |

Alle Netzwerk-Abrufe (Wetter/ÖPNV/RSS) sind fehlertolerant: schlägt ein Abruf fehl (z. B. kein Internet, Feed nicht erreichbar), wird der jeweilige Slide für diesen Zyklus einfach übersprungen statt den Player zu blockieren oder abstürzen zu lassen.

## 🎨 Design-Richtlinien für Inhalte

Damit Bilder/Videos auf dem Screen gut aussehen (richtige Auflösung, kein Beschnitt, lesbar auf Distanz), gibt es einen eigenen Guide für alle, die Inhalte gestalten (z. B. in Canva) – auch ohne technisches Vorwissen:

👉 **[DESIGN-GUIDE.md](DESIGN-GUIDE.md)**

Kurzfassung:

| Aufstellung | Canva-Leinwandgröße |
|---|---|
| Querformat (TV/Monitor) | `1920 x 1080 px` |
| Hochformat (Tablet) | `1080 x 1920 px` |

Der Player beschneidet Bilder nie – bei falschem Seitenverhältnis entstehen stattdessen Balken. Die Hintergrundfarbe/-bild in den Admin-Einstellungen kann das kaschieren. Details, Sicherheitsabstände (Uhr-Overlay unten rechts) und Datei-Empfehlungen: siehe Guide.

---

## 📁 Projekt-Struktur

```
MultiScreenSignage/
├── LICENSE                 ← MIT-Lizenz
├── README.md               ← Diese Datei
├── DESIGN-GUIDE.md         ← 🎨 Design-Richtlinien für Content-Ersteller
├── .gitignore              ← Git-Ignore-Regeln
├── install-signage.sh      ← 🔧 Proxmox Install-Script (Haupt-Deliverable)
└── signage-app/            ← 🐍 Flask-Web-App
    ├── app.py              ← Server mit allen API-Routen
    ├── requirements.txt    ← Python-Abhängigkeiten
    ├── media/              ← 📂 Hochgeladene Medien (wird beim Betrieb befüllt)
    ├── static/
    │   └── style.css
    └── templates/
        ├── admin.html            ← Admin-Oberfläche (Standard-Screen)
        ├── admin_screens.html    ← 🖥️ Screens-Übersicht (anlegen/löschen)
        ├── admin_screen_edit.html← 🖥️ Playlist- & Einstellungs-Editor pro Screen
        ├── admin_widgets.html    ← 🧩 Widgets konfigurieren (Wetter, Countdown, …)
        └── player.html           ← Fullscreen-Player (screen-aware)
```

---

## 🧪 Lokale Entwicklung (ohne Proxmox)

```bash
cd signage-app
pip install -r requirements.txt
python3 app.py
# → http://localhost:8080/admin
```

---

## 🛡️ Lizenz

[MIT](LICENSE) © 2026 HatchetMan111

Du darfst das Projekt **frei nutzen, verändern, weitergeben und kommerziell einsetzen** – einzige Bedingung: Der Lizenzhinweis muss erhalten bleiben.

---

## 💡 FAQ

**Öffnungszeiten-Widget zeigt "Geschlossen", obwohl ich geöffnet habe?**  
Meist ein Zeitzonen-Problem: frische Debian-Container laufen standardmäßig auf UTC statt deiner Ortszeit. Seit diesem Update setzt der Installer die Container-Zeitzone automatisch auf die deines Proxmox-Hosts (`--timezone host`). Bei einer bestehenden Installation reicht ein `--update`, um das nachzuziehen. Zur Kontrolle zeigt die Öffnungszeiten-Karte im Admin-Panel jetzt die aktuelle Server-Zeit an – stimmt die nicht mit deiner Uhr überein, ist das der Grund.

**Brauche ich eine Internetverbindung zum Betreiben?**  
Nur für die Installation (Paket-Download). Danach läuft alles lokal.

**Kann ich mehrere Player gleichzeitig bespielen?**  
Ja, auf zwei Arten: (1) Mehrere Geräte öffnen dieselbe Player-URL und zeigen synchron denselben Content – ideal, wenn überall dasselbe laufen soll. (2) Über **🖥️ Screens** im Admin-Panel legst du unabhängige Screens mit jeweils eigener Playlist an, falls verschiedene Bildschirme unterschiedlichen Content zeigen sollen. Änderungen werden in beiden Fällen spätestens nach 30 Sekunden übernommen (der Player fragt automatisch alle 30s nach).

**Welche Formate werden unterstützt?**  
Bilder: JPG, PNG, GIF, WebP, BMP. Videos: MP4 (empfohlen), WebM, MOV.

**Wie groß darf eine Datei sein?**  
Maximal 500 MB pro Datei.

**Läuft das auch ohne Proxmox?**  
Ja – die Web-App ist reines Python/Flask und läuft auf jedem Linux-Server, Raspberry Pi, oder Docker-Container. Das Install-Script ist auf Proxmox optimiert, aber die `signage-app/` ist universell.
