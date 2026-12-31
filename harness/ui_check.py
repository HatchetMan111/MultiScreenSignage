#!/usr/bin/env python3
"""Playwright-UI-Check für MultiScreenSignage (Mobile, Desktop, PWA, Offline).

Aufruf:
    python3 harness/ui_check.py --base-url http://127.0.0.1:8099 \
        --password DemoPasswort1234 --screenshots-dir /tmp/signage-shots
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

MOBILE_WIDTHS = [320, 360, 375, 390, 414, 430]
DESKTOP_WIDTHS = [768, 1024, 1280, 1440, 1920]
SHOT_WIDTHS = [390, 1440]

FAILURES: list[str] = []
PASSES = 0


def ok(name: str) -> None:
    global PASSES
    PASSES += 1
    print(f"PASS: {name}")


def fail(name: str, detail: str = "") -> None:
    FAILURES.append(name + (f" – {detail}" if detail else ""))
    print(f"FAIL: {name}" + (f" – {detail}" if detail else ""))


MEASURE_JS = r"""
() => {
  const vw = window.innerWidth;
  const de = document.documentElement, bd = document.body;
  const sw = Math.max(de.scrollWidth, bd.scrollWidth);
  window.scrollTo(200, 0);
  const scrollX = window.scrollX;
  window.scrollTo(0, 0);
  const visible = (el) => {
    const s = getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden' || s.opacity === '0') return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const inScroller = (el) => {
    let p = el.parentElement;
    while (p && p !== document.body) {
      const ps = getComputedStyle(p);
      if (['auto', 'scroll', 'hidden', 'clip'].includes(ps.overflowX)) return true;
      p = p.parentElement;
    }
    return false;
  };
  const offenders = [];
  for (const el of document.querySelectorAll('body *')) {
    if (!visible(el) || inScroller(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.right > vw + 1.5 || r.left < -1.5) {
      offenders.push({tag: el.tagName, cls: String(el.className || '').slice(0, 50),
                      left: Math.round(r.left), right: Math.round(r.right)});
    }
  }
  const smallInputs = [];
  for (const el of document.querySelectorAll('input, select, textarea')) {
    if (!visible(el)) continue;
    const s = getComputedStyle(el);
    const type = (el.getAttribute('type') || '').toLowerCase();
    if (['hidden', 'checkbox', 'radio', 'file', 'color'].includes(type)) continue;
    if (parseFloat(s.fontSize) < 16) smallInputs.push({id: el.id, fontSize: s.fontSize});
  }
  const smallTargets = [];
  for (const el of document.querySelectorAll(
      'button, .btn, .ghost-btn, .act-btn, .zc-back, input:not([type=hidden]), select, textarea, .player-url, .search-result')) {
    if (!visible(el)) continue;
    let target = el;
    if (el.matches('input[type=checkbox], input[type=radio]')) {
      const lbl = el.closest('label');
      if (lbl) target = lbl;
    }
    const r = target.getBoundingClientRect();
    if (r.height < 38 || r.width < 30) {
      smallTargets.push({tag: el.tagName, id: el.id, cls: String(el.className || '').slice(0, 40),
                         w: Math.round(r.width), h: Math.round(r.height)});
    }
  }
  return {vw, sw, scrollX, offenders: offenders.slice(0, 6),
          smallInputs: smallInputs.slice(0, 6), smallTargets: smallTargets.slice(0, 8)};
}
"""


def measure(page) -> dict:
    return page.evaluate(MEASURE_JS)


def new_context(browser, width: int, height: int, mobile: bool, state=None):
    kwargs = {"viewport": {"width": width, "height": height}}
    if mobile:
        kwargs.update({"is_mobile": True, "has_touch": True, "device_scale_factor": 3})
    if state is not None:
        kwargs["storage_state"] = state
    return browser.new_context(**kwargs)


def attach_error_collectors(page):
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
    page.on("console", lambda msg: errors.append(f"console: {msg.text}") if msg.type == "error" else None)
    return errors


def wait_ready(page, path: str) -> None:
    if path.startswith("/player"):
        try:
            page.wait_for_selector(".slide.active, .no-media", timeout=8000)
        except Exception:
            pass
    else:
        page.wait_for_load_state("domcontentloaded")


def check_mobile_route(browser, base, path, width, state, shots_dir: Path | None):
    height = 844 if width >= 375 else 780
    ctx = new_context(browser, width, height, True, state)
    page = ctx.new_page()
    errors = attach_error_collectors(page)
    url = base + path
    page.goto(url, wait_until="domcontentloaded")
    wait_ready(page, path)
    page.wait_for_timeout(250)
    data = measure(page)
    label = f"mobil {width}px {path}"
    if data["sw"] > data["vw"] + 1 or data["scrollX"] != 0:
        fail(f"kein horizontales Scrollen ({label})", f"scrollWidth={data['sw']} vw={data['vw']} scrollX={data['scrollX']} {data['offenders']}")
    elif data["offenders"]:
        fail(f"keine Überläufer ({label})", str(data["offenders"]))
    else:
        ok(f"Layout ok ({label})")
    if data["smallInputs"]:
        fail(f"Eingaben >= 16px ({label})", str(data["smallInputs"]))
    if data["smallTargets"]:
        fail(f"Touch-Ziele >= 38px ({label})", str(data["smallTargets"]))
    if errors:
        fail(f"keine JS-/Konsolenfehler ({label})", " | ".join(errors[:3]))
    if shots_dir is not None and width in SHOT_WIDTHS:
        name = ("login" if path.startswith("/admin/login") else path.strip("/").replace("/", "_")) + f"-{width}.png"
        page.screenshot(path=str(shots_dir / name), full_page=False)
    ctx.close()


def check_desktop_route(browser, base, path, width, state, check_focus=True, shots_dir: Path | None = None):
    height = 900 if width >= 1280 else 800
    ctx = new_context(browser, width, height, False, state)
    page = ctx.new_page()
    errors = attach_error_collectors(page)
    url = base + path
    page.goto(url, wait_until="domcontentloaded")
    wait_ready(page, path)
    page.wait_for_timeout(200)
    data = measure(page)
    label = f"desktop {width}px {path}"
    if data["sw"] > data["vw"] + 1 or data["offenders"]:
        fail(f"kein horizontales Scrollen ({label})", f"scrollWidth={data['sw']} vw={data['vw']} {data['offenders']}")
    else:
        ok(f"Layout ok ({label})")
    if check_focus and not path.startswith("/player"):
        page.keyboard.press("Tab")
        focus = page.evaluate("""() => {
          const e = document.activeElement;
          if (!e || e === document.body) return {ok: false, tag: 'body'};
          const s = getComputedStyle(e);
          return {ok: s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0,
                  tag: e.tagName, outline: s.outlineStyle + ' ' + s.outlineWidth};
        }""")
        if not focus["ok"]:
            fail(f"focus-visible sichtbar ({label})", str(focus))
    if errors:
        fail(f"keine JS-/Konsolenfehler ({label})", " | ".join(errors[:3]))
    if shots_dir is not None and width in SHOT_WIDTHS:
        name = ("login" if path.startswith("/admin/login") else path.strip("/").replace("/", "_")) + f"-{width}.png"
        page.screenshot(path=str(shots_dir / name), full_page=False)
    ctx.close()


def check_pwa(browser, base, secure: bool):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    page = ctx.new_page()
    errors = attach_error_collectors(page)
    page.goto(base + "/player", wait_until="domcontentloaded")
    wait_ready(page, "/player")
    info = page.evaluate("""async () => {
      const link = document.querySelector('link[rel="manifest"]');
      const out = {manifestHref: link ? link.getAttribute('href') : null, meta: {}, icons: []};
      out.meta.viewport = (document.querySelector('meta[name="viewport"]') || {}).content || '';
      out.meta.theme = (document.querySelector('meta[name="theme-color"]') || {}).content || '';
      out.meta.appleCapable = (document.querySelector('meta[name="apple-mobile-web-app-capable"]') || {}).content || '';
      out.meta.appleTitle = (document.querySelector('meta[name="apple-mobile-web-app-title"]') || {}).content || '';
      out.meta.appleIcon = (document.querySelector('link[rel="apple-touch-icon"]') || {}).href || '';
      if (link) {
        const r = await fetch(link.href);
        out.manifestStatus = r.status;
        const m = await r.json();
        out.manifest = {name: m.name, short_name: m.short_name, start_url: m.start_url,
                        scope: m.scope, display: m.display, theme_color: m.theme_color,
                        background_color: m.background_color, icons: m.icons};
      }
      const iconUrls = new Set();
      if (out.manifest) out.manifest.icons.forEach(i => iconUrls.add(i.src));
      if (out.meta.appleIcon) iconUrls.add(out.meta.appleIcon);
      for (const src of iconUrls) {
        const img = new Image();
        img.src = src;
        await new Promise(res => { img.onload = res; img.onerror = res; });
        out.icons.push({src, naturalWidth: img.naturalWidth, naturalHeight: img.naturalHeight});
      }
      return out;
    }""")
    if not info["manifestHref"] or info.get("manifestStatus") != 200:
        fail("PWA: Manifest verlinkt und 200", str(info.get("manifestStatus")))
    else:
        ok("PWA: Manifest verlinkt und 200")
    m = info.get("manifest") or {}
    required = ["name", "short_name", "start_url", "display", "theme_color", "background_color"]
    if all(m.get(k) for k in required) and m.get("display") == "standalone":
        ok("PWA: Manifest-Pflichtfelder + display standalone")
    else:
        fail("PWA: Manifest-Pflichtfelder", json.dumps({k: m.get(k) for k in required}))
    purposes = {i.get("purpose", "any") for i in m.get("icons", [])}
    sizes = {i.get("sizes") for i in m.get("icons", [])}
    if {"192x192", "512x512"} <= sizes and "maskable" in purposes:
        ok("PWA: Icons 192/512 + maskable deklariert")
    else:
        fail("PWA: Icons deklariert", f"sizes={sizes} purposes={purposes}")
    bad_icons = [i for i in info["icons"] if i["naturalWidth"] == 0]
    if info["icons"] and not bad_icons:
        ok(f"PWA: {len(info['icons'])} Icon-URLs laden mit natürlicher Größe")
    else:
        fail("PWA: Icons laden", str(bad_icons or info["icons"]))
    if "viewport-fit=cover" in info["meta"]["viewport"] and info["meta"]["theme"] and info["meta"]["appleCapable"] == "yes":
        ok("PWA: viewport-fit=cover + theme-color + Apple-Metas")
    else:
        fail("PWA: Meta-Tags", str(info["meta"]))
    apple = [i for i in info["icons"] if "apple-touch-icon" in i["src"]]
    if apple and apple[0]["naturalWidth"] == 180:
        ok("PWA: apple-touch-icon 180x180")
    else:
        fail("PWA: apple-touch-icon 180x180", str(apple))

    if not secure:
        print("INFO: Kein Secure Context (HTTP-LAN) – Service Worker/Offline werden übersprungen.")
        ctx.close()
        return
    try:
        page.evaluate("() => navigator.serviceWorker.ready.then(() => true)")
        ok("PWA: Service Worker ready (Secure Context)")
    except Exception as exc:
        fail("PWA: Service Worker ready", str(exc))
        ctx.close()
        return
    page.wait_for_function("async () => (await caches.keys()).length > 0", timeout=10000)
    keys = page.evaluate("async () => await caches.keys()")
    ok(f"PWA: Cache angelegt ({', '.join(keys)})") if keys else fail("PWA: Cache angelegt", "keine Caches")
    cache_urls = page.evaluate("""async () => {
      const out = [];
      for (const name of await caches.keys()) {
        const cache = await caches.open(name);
        for (const req of await cache.keys()) out.push(req.url);
      }
      return out;
    }""")
    leaked = [u for u in cache_urls if "/api/" in u]
    if leaked:
        fail("PWA: keine API-Antworten im Cache", str(leaked[:3]))
    else:
        ok("PWA: keine API-Antworten im Cache")

    # Offline-Test: Reload der Player-Seite -> App-Shell + klare Offline-Meldung
    ctx.set_offline(True)
    try:
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#netStatus:not(.hidden)", timeout=10000)
        text = page.inner_text("#netStatus")
        if "Keine Verbindung" in text:
            ok("Offline: Player-Shell lädt + klare Offline-Meldung")
        else:
            fail("Offline: Offline-Meldung", text)
        if page.evaluate("document.body.innerText.trim().length") > 0:
            ok("Offline: keine weiße Seite")
        else:
            fail("Offline: leere Seite")
    except Exception as exc:
        fail("Offline: Reload mit App-Shell", str(exc))
    ctx.set_offline(False)
    try:
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#netStatus.hidden", state="attached", timeout=10000)
        page.wait_for_function("document.getElementById('netStatus').classList.contains('hidden')", timeout=10000)
        ok("Offline→Online: Verbindung kommt automatisch zurück")
    except Exception as exc:
        fail("Offline→Online: Wiederanbindung", str(exc))
    unexpected = [e for e in errors if "status of 503" not in e]
    if unexpected:
        fail("PWA: keine JS-/Konsolenfehler", " | ".join(unexpected[:3]))
    ctx.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8099")
    parser.add_argument("--password", default="DemoPasswort1234")
    parser.add_argument("--screenshots-dir", default="")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    shots_dir = Path(args.screenshots_dir) if args.screenshots_dir else None
    if shots_dir:
        shots_dir.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch()

        # 1) Login-Seite (ausgeloggt) + Login
        anon_ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        anon_page = anon_ctx.new_page()
        anon_errors = attach_error_collectors(anon_page)
        anon_page.goto(base + "/admin/login", wait_until="domcontentloaded")
        if "autocomplete=\"current-password\"" in anon_page.content() or "current-password" in anon_page.content():
            ok("Login: Passwortfeld mit autocomplete")
        else:
            fail("Login: autocomplete")
        anon_page.fill("#password", args.password)
        anon_page.click("button[type=submit]")
        try:
            anon_page.wait_for_url("**/admin", timeout=8000)
        except Exception:
            pass
        if anon_page.url.rstrip("/").endswith("/admin"):
            ok("Login mit Admin-Passwort funktioniert")
        else:
            fail("Login mit Admin-Passwort", anon_page.url)
        if anon_errors:
            fail("Login: keine JS-Fehler", " | ".join(anon_errors[:3]))
        state = anon_ctx.storage_state()

        # Test-Screen anlegen (und am Ende wieder entfernen)
        screen_id = anon_page.evaluate("""async () => {
          const r = await fetch('/api/screens', {method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({name: 'UI-Check'})});
          return (await r.json()).id;
        }""")
        media = anon_page.evaluate("async () => await (await fetch('/api/media')).json()")
        if media:
            anon_page.evaluate("""async (id) => {
              const media = await (await fetch('/api/media')).json();
              await fetch('/api/screens/' + encodeURIComponent(id), {method: 'PUT',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({playlist: media.slice(0, 3).map(m => m.filename), layout: 'grid_4'})});
            }""", screen_id)
        anon_ctx.close()

        auth_routes = ["/admin", "/admin/screens", "/admin/widgets", f"/admin/screens/{screen_id}"]
        player_routes = ["/player", f"/player/{screen_id}"]

        # 2) Mobile: Login-Seite + alle Routen
        for width in MOBILE_WIDTHS:
            ctx = new_context(browser, width, 844 if width >= 375 else 780, True, None)
            page = ctx.new_page()
            errs = attach_error_collectors(page)
            page.goto(base + "/admin/login", wait_until="domcontentloaded")
            data = measure(page)
            label = f"mobil {width}px /admin/login"
            if data["sw"] > data["vw"] + 1 or data["offenders"]:
                fail(f"kein horizontales Scrollen ({label})", str(data["offenders"]))
            if data["smallInputs"]:
                fail(f"Eingaben >= 16px ({label})", str(data["smallInputs"]))
            if data["smallTargets"]:
                fail(f"Touch-Ziele >= 38px ({label})", str(data["smallTargets"]))
            if errs:
                fail(f"keine JS-Fehler ({label})", " | ".join(errs[:3]))
            if shots_dir and width in SHOT_WIDTHS:
                page.screenshot(path=str(shots_dir / f"login-{width}.png"), full_page=False)
            ctx.close()
            for route in auth_routes + player_routes:
                check_mobile_route(browser, base, route, width, state, shots_dir)

        # 3) Desktop / Tablet
        for width in DESKTOP_WIDTHS:
            for route in auth_routes + player_routes:
                check_desktop_route(browser, base, route, width, state, check_focus=(width in (1280, 1440)), shots_dir=shots_dir)

        # 3b) Server-Uhr: sekundengenauer Mitlauf, Zeitzone, Vorschau mit Server-Zeit
        clock_ctx = browser.new_context(viewport={"width": 1440, "height": 900}, storage_state=state)
        cpage = clock_ctx.new_page()
        cerrs = attach_error_collectors(cpage)
        cpage.goto(base + "/admin", wait_until="domcontentloaded")
        cpage.wait_for_timeout(1200)
        c1 = cpage.evaluate(
            "() => ({srv: document.getElementById('serverTimeValue').textContent,"
            " diff: document.getElementById('serverTimeDiff').textContent})"
        )
        cpage.wait_for_timeout(2100)
        c2 = cpage.evaluate(
            "() => ({srv: document.getElementById('serverTimeValue').textContent,"
            " diff: document.getElementById('serverTimeDiff').textContent})"
        )

        def hms_secs(v: str) -> int:
            h, m, s = (int(x) for x in v.split(":"))
            return h * 3600 + m * 60 + s

        delta = (hms_secs(c2["srv"]) - hms_secs(c1["srv"])) % 86400
        if 1 <= delta <= 3:
            ok("Server-Zeit tickt sekundengenau weiter (nicht nur alle 15 s)")
        else:
            fail("Server-Zeit tickt sekundengenau weiter", f"{c1['srv']} → {c2['srv']}")
        if "stimmt mit deiner Uhr überein" in c2["diff"]:
            ok("Server-Zeit meldet Sync mit Browser-Uhr")
        else:
            fail("Server-Zeit meldet Sync mit Browser-Uhr", c2["diff"])
        if "wird geprüft" not in c1["diff"]:
            ok("Sync-Anzeige sofort nach Laden gefüllt")
        else:
            fail("Sync-Anzeige sofort nach Laden gefüllt", c1["diff"])
        if cerrs:
            fail("Server-Zeit ohne JS-Fehler", " | ".join(cerrs[:3]))
        else:
            ok("Server-Zeit ohne JS-Fehler")
        clock_ctx.close()

        tz_ctx = browser.new_context(
            viewport={"width": 1440, "height": 900}, storage_state=state, timezone_id="Pacific/Honolulu"
        )
        tz_page = tz_ctx.new_page()
        tz_errs = attach_error_collectors(tz_page)
        tz_page.goto(base + "/admin", wait_until="domcontentloaded")
        tz_fake = tz_page.evaluate(
            """async () => {
              const orig = window.fetch;
              const pad = n => String(n).padStart(2, '0');
              const bw = new Date(Date.now() + 3600 * 1000);
              const hh = bw.getUTCHours(), mm = bw.getUTCMinutes();
              const srvTime = pad(hh) + ':' + pad(mm) + ':' + pad(bw.getUTCSeconds());
              const iso = bw.getUTCFullYear() + '-' + pad(bw.getUTCMonth() + 1) + '-' + pad(bw.getUTCDate())
                + 'T' + srvTime + '.000+01:00';
              const pyWeekday = (bw.getUTCDay() + 6) % 7;
              const fmt = m => pad(Math.floor((m % 1440) / 60)) + ':' + pad((m % 1440) % 60);
              const wallMin = hh * 60 + mm;
              const openStr = fmt(wallMin - 60 + 1440), closeStr = fmt(wallMin + 60 + 1440);
              window.fetch = async () => ({ok: true, status: 200, json: async () => ({
                server_time: srvTime, server_now: iso,
                server_timezone: 'Europe/Berlin', seconds_ago: 1})});
              await pollServerTime();
              window.fetch = orig;
              document.getElementById('ohEnabled').checked = true;
              const row = document.querySelector('.oh-day-row[data-day="' + pyWeekday + '"]');
              row.querySelector('.oh-closed').checked = false;
              row.querySelector('.oh-open').value = openStr;
              row.querySelector('.oh-close').value = closeStr;
              updateHoursPreview();
              return {
                srv: document.getElementById('serverTimeValue').textContent,
                srvTime, closeStr,
                diff: document.getElementById('serverTimeDiff').textContent,
                preview: document.getElementById('ohPreview').textContent};
            }"""
        )
        expected_close = "Geöffnet bis " + tz_fake["closeStr"] + " Uhr"
        if abs(hms_secs(tz_fake["srv"]) - hms_secs(tz_fake["srvTime"])) <= 2:
            ok("Server-Uhr zeigt Server-Wanduhr trotz anderer Browser-Zeitzone")
        else:
            fail("Server-Uhr zeigt Server-Wanduhr trotz anderer Browser-Zeitzone", tz_fake["srv"])
        if ("weicht" in tz_fake["diff"] and "Europe/Berlin" in tz_fake["diff"]
                and "Pacific/Honolulu" in tz_fake["diff"]):
            ok("Abweichende Zeitzone wird in der Sync-Anzeige benannt")
        else:
            fail("Abweichende Zeitzone wird in der Sync-Anzeige benannt", tz_fake["diff"])
        if expected_close in tz_fake["preview"]:
            ok("Öffnungszeiten-Vorschau rechnet mit Server-Zeit, nicht Browser-Zeit")
        else:
            fail("Öffnungszeiten-Vorschau rechnet mit Server-Zeit", tz_fake["preview"])
        if tz_errs:
            fail("Server-Zeit (andere Zeitzone) ohne JS-Fehler", " | ".join(tz_errs[:3]))
        else:
            ok("Server-Zeit (andere Zeitzone) ohne JS-Fehler")
        tz_ctx.close()

        # 4) PWA + Offline
        secure = base.startswith("https://") or any(h in base for h in ("localhost", "127.0.0.1"))
        check_pwa(browser, base, secure)

        # Aufräumen: UI-Check-Screen entfernen
        cleanup_ctx = new_context(browser, 1280, 800, False, state)
        cp = cleanup_ctx.new_page()
        cp.goto(base + "/admin", wait_until="domcontentloaded")
        cp.evaluate("""async (id) => {
          await fetch('/api/screens/' + encodeURIComponent(id), {method: 'DELETE'});
        }""", screen_id)
        cleanup_ctx.close()
        browser.close()

    print("")
    print(f"ERGEBNIS: {PASSES} PASS, {len(FAILURES)} FAIL")
    if FAILURES:
        for f in FAILURES:
            print("  - " + f)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
