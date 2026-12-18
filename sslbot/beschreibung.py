"""Selbstbeschreibung des ShellShock-Live-Bots: manifest.yaml, settings-schema.yaml, Preset just_play (mit
mode_loop) und data/*.md im Vault. Aufruf über `main.py --publish` und bei jedem Start. Nur bei Änderung schreiben.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import yaml

from . import BOT_VERSION, SPIEL

KOPF = "# generiert von main.py --publish – Struktur in bots/shellshock-live/sslbot/beschreibung.py ändern\n"

AUFGABEN = [
    ("farmen", "🎯 XP-Runden farmen", "Lobby „4,08x XP farm“ erstellen, alle bereit, Runde spielen (Abpraller), danach neue Runde"),
    ("warten", "⏸️ Warten", "Pause für die eingestellten Minuten"),
]

LOBBY_STANDARD = [
    ("Modus", 1, "Abpraller"), ("Modus", 2, "Jeder gegen jeden"), ("Spieler", 1, "8"), ("LP", 1, "300"),
    ("Wind", 1, "Hoch"), ("Schussart", 1, "Einzel"), ("Nur Freunde", 1, "Nein"), ("Ranked", 1, "Nein"),
    ("Zugdauer", 1, "30"), ("Starting Weapons", 1, "1"), ("Schussbahn", 1, "An"), ("Items", 1, "Aus"),
    ("Max. Levelunterschied", 1, "Jeder"), ("Waffenstufe wählen", 1, "Nein"), ("Zahnräder wetten", 1, "Nein"),
    ("Mod", 1, "Keine"),
]

LOBBY_1G1 = [
    ("Modus", 1, "Deathmatch"), ("Modus", 2, "Teamschlacht"), ("Spieler", 1, "2"), ("LP", 1, "600"),
    ("Wind", 1, "Hoch"), ("Schussart", 1, "Einzel"), ("Nur Freunde", 1, "Nein"), ("Ranked", 1, "Ja"),
    ("Zugdauer", 1, "20"), ("Starting Weapons", 1, "1"), ("Schussbahn", 1, "An"), ("Items", 1, "An"),
    ("Max. Levelunterschied", 1, "20"), ("Waffenstufe wählen", 1, "Nein"), ("Zahnräder wetten", 1, "Nein"),
    ("Mod", 1, "Keine"), ("Obstacles", 1, "Hoch"),
]
WERTE_1G1 = {"lobby.name": "3,42x XP 1v1", "lobby.zugdauer": "20", "lobby.spieler": "2", "lobby.nur_freunde": False,
             "lobby.kick_nach_s": 20, "spiel.schnell": True}


OVERLAY_TEXT = ("Zeichnet über das Spiel, was der Bot erkennt und wie er schießen will: Boden, Panzer, Banden, geplante Bahn, "
                "erwarteter Schaden und danach den echten Flug. Wirkt sofort, auch während der Bot läuft.")


def _spielername() -> str:
    """Eigener Spielername – fragt der Installer ab (daten/spieler.json). Im Dashboard unter Custom änderbar."""
    try:
        return str(json.loads((Path(__file__).resolve().parents[1] / "daten" / "spieler.json")
                              .read_text(encoding="utf-8-sig")).get("name") or "").strip()
    except Exception:
        return ""


def _vault_root() -> Path:
    cfg = json.loads((Path(os.environ.get("DASHBOARD_CONFIG") or Path.home() / ".bot-control-center" / "config.json"))
                     .read_text(encoding="utf-8-sig"))
    return Path(cfg["obsidian_vault"]) / cfg.get("vault_root_folder", "Bots")


def _schreiben(p: Path, text: str) -> bool:
    try:
        if p.read_text(encoding="utf-8") == text:
            return False
    except FileNotFoundError:
        pass
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)
    return True


def _yaml(obj) -> str:
    return KOPF + yaml.safe_dump(obj, allow_unicode=True, sort_keys=False, width=200)


def _tabelle(spalten: list[str], zeilen: list[dict]) -> str:
    def z(v) -> str:
        return (str(v) if v is not None else "").replace("|", "/").replace("\n", " ").strip() or "-"
    t = ["---\nschema_version: 1\nid_column: id\nlabel_column: name\n---",
         "| " + " | ".join(spalten) + " |", "| " + " | ".join("---" for _ in spalten) + " |"]
    t += ["| " + " | ".join(z(r.get(c)) for c in spalten) + " |" for r in zeilen]
    return "\n".join(t) + "\n"


def manifest() -> dict:
    args = ["-u", "{bots_path}/{game}/main.py", "--game", "{game}", "--account", "{account}", "--profile", "{profile}"]
    return {
        "schema_version": 1, "id": SPIEL, "name": "ShellShock Live", "icon": "💥", "color": "#e11d48",
        "description": "Erstellt immer wieder die Lobby „4,08x XP farm“ (Abpraller, Wind hoch), wartet bis alle bereit "
                       "sind, wirft Trödler raus, spielt die Runde mit Banden- und Windberechnung und drückt danach 3x-Tempo.",
        "bot": {
            "version": BOT_VERSION, "protocol_version": 1, "heartbeat_interval_s": 10,
            "compatible_schemas": {"settings": [1], "state": [1], "preset": [1], "data": [1]},
            "launch": {"command": "{bots_path}/{game}/.venv/Scripts/python.exe", "cwd": "{bots_path}/{game}",
                       "env": {"PYTHONIOENCODING": "utf-8"}, "args": args},
        },
        "setup": {
            "intro": "Bevor der Bot zum ersten Mal spielt, prüft der Assistent Steam, das Spiel, die Spielsprache und deinen Spielernamen.",
            "steps": [
                {"id": "steam", "title": "Steam installieren",
                 "description": "ShellShock Live läuft über Steam. Falls Steam fehlt: Seite öffnen, Steam installieren und mit deinem Konto anmelden.\n\nDas Dashboard erkennt die Installation automatisch.",
                 "command": "{python}", "check": ["{shared}/setup_helfer.py", "steam"],
                 "open": "https://store.steampowered.com/about/", "open_label": "Steam-Seite öffnen", "poll_s": 5},
                {"id": "spiel", "title": "ShellShock Live installieren",
                 "description": "Öffnet Steam direkt bei ShellShock Live. Dort **Installieren** anklicken und warten, bis der Download fertig ist.",
                 "command": "{python}", "check": ["{shared}/setup_helfer.py", "steam-app", "326460"],
                 "open": "steam://install/326460", "open_label": "In Steam installieren", "poll_s": 10},
                {"id": "sprache", "title": "Spielsprache auf Deutsch stellen",
                 "description": "Der Bot liest die Texte im Spiel auf Deutsch.\n\nSpiel starten → **Einstellungen** → **Sprache** → **Deutsch**. Danach das Spiel wieder schließen.",
                 "open": "steam://rungameid/326460", "open_label": "Spiel starten", "confirm_label": "Sprache ist Deutsch"},
                {"id": "name", "title": "Deinen Spielernamen eintragen", "kind": "input",
                 "description": "Genau so, wie er im Spiel über deinem Panzer steht. Daran erkennt der Bot seinen eigenen Panzer.",
                 "field": {"key": "spiel.name", "label": "Spielername", "placeholder": "Name wie im Spiel"}},
            ],
        },
        "features": {"just_play": True, "custom": True, "live_control": True, "history": True, "debug": True, "flow": True},
        "settings_schema": "settings-schema.yaml",
        "data_sources": {"aufgaben": "data/aufgaben.md", "waffen": "data/waffen.md"},
        "presets": ["just_play", "1g1"],
        "quick_start": [
            {"profile": "just_play", "label": "4,08x Farm", "icon": "🎯",
             "description": "8er-Lobby mit Abpraller-Modus (4,08x XP)"},
            {"profile": "1g1", "label": "3,42x 1 gegen 1", "icon": "⚡",
             "description": "Schnelles Duell (3,42x XP): nah heranfahren, Schuss in höchstens 5 Sekunden"},
        ],
        "quick_toggles": [{"key": "spiel.overlay", "label": "Anzeige im Spiel", "description": OVERLAY_TEXT}],
        "force_tasks": [
            {"id": "neue_lobby", "label": "🔁 Neue Lobby", "description": "Aktuelle Lobby/Runde verlassen und neu erstellen"},
            {"id": "jetzt_starten", "label": "▶️ Nicht mehr warten", "description": "Trödler sofort rauswerfen"},
        ],
        "status_metrics": [
            {"key": "runden", "label": "Runden"}, {"key": "schuesse", "label": "Schüsse"},
            {"key": "treffer", "label": "Treffer"}, {"key": "xp_runde", "label": "XP letzte Runde"},
            {"key": "spieler", "label": "Spieler in Lobby"}, {"key": "zustand", "label": "Bildschirm"},
            {"key": "waffe", "label": "Waffe"}, {"key": "wind", "label": "Wind"},
        ],
        "watchdog": {"heartbeat_timeout_s": 60, "stuck_after_s": 3600, "no_progress_after_s": 1800,
                     "progress_keys": ["runden", "schuesse", "lobby_spieler"], "max_restarts_per_hour": 4},
        "emulator": {"adapter": "pc", "package": "ShellShockLive.exe"},
    }


def _nur(*ids: str) -> dict:
    return {"field": "id", "in": list(ids)}


def schema() -> dict:
    item = [
        {"key": "minuten", "type": "number", "label": "Höchstens (Minuten)", "default": 0, "min": 0, "max": 1440,
         "unit": "min", "help": "0 = ohne Zeitgrenze"},
        {"key": "anzahl", "type": "number", "label": "Runden", "default": 0, "min": 0, "max": 9999,
         "help": "0 = unbegrenzt", "visible_if": _nur("farmen")},
    ]
    return {
        "schema_version": 1, "game": SPIEL,
        "sections": [
            {"id": "ablauf", "label": "Ablauf", "icon": "🧭", "fields": [
                {"key": "ablauf", "type": "ordered-list", "label": "Aufgaben", "items_from": {"source": "aufgaben"},
                 "allow_disable": True, "item_fields": item,
                 "default": [{"id": a, "enabled": a == "farmen", "minuten": 0, "anzahl": 0} for a, _, _ in AUFGABEN]},
                {"key": "wiederholen", "type": "toggle", "label": "Danach von vorn beginnen", "default": True},
            ]},
            {"id": "lobby", "label": "Lobby (4,08x XP)", "icon": "🏠", "fields": [
                {"key": "lobby.name", "type": "text", "label": "Lobby-Name", "default": "4,08x XP farm"},
                {"key": "lobby.zugdauer", "type": "dropdown", "label": "Zugdauer", "default": "30",
                 "options": [{"value": v, "label": f"{v} s"} for v in ("20", "30", "40")]},
                {"key": "lobby.spieler", "type": "dropdown", "label": "Spieler", "default": "8",
                 "options": [{"value": str(v), "label": str(v)} for v in range(2, 9)]},
                {"key": "lobby.nur_freunde", "type": "toggle", "label": "Nur Freunde", "default": False,
                 "description": "Aus = jeder aus eurer Farm-Gruppe kann beitreten (Lobby-Name sagt, worum es geht)."},
                {"key": "lobby.kick_nach_s", "type": "number", "label": "Nicht-Bereite rauswerfen nach", "default": 20,
                 "min": 5, "max": 300, "unit": "s", "description": "Zählt erst, wenn die Lobby voll ist."},
                {"key": "lobby.kick_aktiv", "type": "toggle", "label": "Trödler rauswerfen", "default": True},
                {"key": "lobby.start_ohne_voll_min", "type": "number", "label": "Auch ohne volle Lobby starten nach",
                 "default": 0, "min": 0, "max": 60, "unit": "min",
                 "help": "0 = immer auf volle Lobby warten; sonst Spielerzahl auf die Anwesenden senken"},
            ]},
            {"id": "spiel", "label": "Im Spiel", "icon": "🎯", "fields": [
                {"key": "spiel.tempo3", "type": "toggle", "label": "Nach dem Kampf 3-fache Geschwindigkeit drücken", "default": True},
                {"key": "spiel.schnell", "type": "toggle", "label": "Schnelles 1 gegen 1 (Züge höchstens 5 Sekunden)", "default": False,
                 "description": "Nutzt die 3,42x-Lobby (Deathmatch, 2 Spieler, 600 LP), fährt nah an den Gegner und schießt sofort."},
                {"key": "spiel.schnell_abstand", "type": "number", "label": "1 gegen 1: Abstand zum Gegner", "default": 180,
                 "min": 120, "max": 700, "unit": "px", "visible_if": {"field": "spiel.schnell", "in": [True]}},
                {"key": "spiel.overlay", "type": "toggle", "label": "Anzeige im Spiel", "default": True,
                 "description": OVERLAY_TEXT},
                {"key": "spiel.zielen", "type": "toggle", "label": "Automatisch zielen und schießen", "default": True},
                {"key": "spiel.name", "type": "text", "label": "Eigener Spielername (genau wie im Spiel)", "default": _spielername(),
                 "help": "Damit erkennt der Bot den eigenen Panzer und zählt die Gegner richtig."},
                {"key": "spiel.rechenzeit_s", "type": "number", "label": "Höchstens rechnen", "default": 10, "min": 1,
                 "max": 20, "unit": "s"},
                {"key": "spiel.gruendlich", "type": "toggle", "label": "Gründlich rechnen (feines Raster, mehr Härtetests)", "default": True},
                {"key": "spiel.rand_start", "type": "toggle", "label": "Zu Rundenbeginn Richtung Kartenrand fahren (lebt länger)", "default": True},
                {"key": "spiel.bewegen", "type": "toggle", "label": "Zu einem besseren Platz fahren, wenn von hier kein sicherer Bandenschuss geht", "default": True},
                {"key": "spiel.lernen", "type": "toggle", "label": "Flugbahn nach jedem Schuss nachkalibrieren", "default": True},
            ]},
            {"id": "allgemein", "label": "Allgemein", "icon": "⚙️", "collapsed": True, "fields": [
                {"key": "live_bild", "type": "toggle", "label": "Live-Bild ans Dashboard senden", "default": True},
                {"key": "spiel_starten", "type": "toggle", "label": "ShellShock Live selbst über Steam starten", "default": True},
                {"key": "bericht.ntfy_thema", "type": "text", "label": "Stundenbericht per ntfy (Thema)", "default": "",
                 "placeholder": "leer = aus",
                 "help": "Optional: eigenes ntfy.sh-Thema für einen Push-Bericht zu jeder vollen Stunde. Leer = kein Bericht."},
            ]},
        ],
    }


def mode_loop() -> dict:
    nodes = [{"id": "start", "label": "Start", "kind": "start"},
             {"id": "fenster", "label": "ShellShock Live offen?", "kind": "check"},
             {"id": "farmen", "label": "🎯 XP-Runden farmen", "kind": "mode", "mode": "farmen",
              "description": "Lobby erstellen → einstellen → bereit → Trödler raus → spielen → 3x-Tempo → von vorn"},
             {"id": "warten", "label": "⏸️ Warten", "kind": "mode", "mode": "warten"},
             {"id": "ende", "label": "Liste fertig", "kind": "check"},
             {"id": "fertig", "label": "Fertig", "kind": "end"}]
    edges = [{"from": "start", "to": "fenster"}, {"from": "fenster", "to": "farmen"},
             {"from": "farmen", "to": "warten"}, {"from": "warten", "to": "ende"},
             {"from": "ende", "to": "farmen", "kind": "if", "label": "von vorn"},
             {"from": "ende", "to": "fertig", "kind": "else", "label": "Ende"}]
    return {"start": "start", "nodes": nodes, "edges": edges}


def preset_just_play(sch: dict) -> dict:
    from dashboard_link import defaults_from_schema
    return {"schema_version": 1, "game": SPIEL, "name": "just_play", "label": "Just Play – 4,08x XP farmen",
            "description": "Erstellt endlos die 4,08x-Lobby und spielt die Runden.",
            "highlights": ["lobby.name", "lobby.kick_nach_s", "spiel.tempo3", "spiel.zielen"],
            "values": defaults_from_schema(sch), "mode_loop": mode_loop()}


def preset_1g1(sch: dict) -> dict:
    from dashboard_link import defaults_from_schema
    werte = defaults_from_schema(sch)
    for pfad, v in WERTE_1G1.items():
        o, teile = werte, pfad.split(".")
        for t in teile[:-1]:
            o = o.setdefault(t, {})
        o[teile[-1]] = v
    return {"schema_version": 1, "game": SPIEL, "name": "1g1", "label": "1 gegen 1 – 3,42x XP (schnell)",
            "description": "Duell mit 3,42x XP: nah an den Gegner fahren, Schuss in höchstens 5 Sekunden, danach 3x-Tempo.",
            "highlights": ["lobby.name", "spiel.schnell", "spiel.schnell_abstand", "spiel.tempo3"],
            "values": werte, "mode_loop": mode_loop()}


def veroeffentlichen() -> list[str]:
    from . import waffen
    root = _vault_root()
    d = root / SPIEL
    out: list[str] = []

    def w(p: Path, text: str) -> None:
        if _schreiben(p, text):
            out.append(str(p))

    sch = schema()
    w(d / "manifest.yaml", _yaml(manifest()))
    w(d / "settings-schema.yaml", _yaml(sch))
    w(root / "presets" / f"{SPIEL}_just_play.yaml", _yaml(preset_just_play(sch)))
    w(root / "presets" / f"{SPIEL}_1g1.yaml", _yaml(preset_1g1(sch)))
    w(d / "data" / "aufgaben.md", _tabelle(["id", "name", "beschreibung"],
                                           [{"id": a, "name": n, "beschreibung": b} for a, n, b in AUFGABEN]))
    w(d / "data" / "waffen.md", _tabelle(
        ["id", "name", "englisch", "familie", "stufe", "klasse", "eignung", "beschreibung"],
        [{"id": x.id, "name": x.de, "englisch": x.en, "familie": x.familie, "stufe": x.stufe, "klasse": x.klasse,
          "eignung": f"{x.eignung:.2f}", "beschreibung": x.beschreibung} for x in waffen.alle()]))
    acc = d / "accounts" / "main.md"
    if not acc.exists():
        _n = (_spielername() or "Mein Account").replace('"', "")
        w(acc, f"---\nschema_version: 1\nid: main\nname: \"{_n}\"\ngame: shellshock-live\nenabled: true\n"
               f"emulator: {{ instance: pc }}\ntags: [pc, steam]\n---\n# ShellShock Live – {_n}\n\n"
               "Läuft am PC über Steam. Der Bot startet das Spiel bei Bedarf selbst.\n")
    w(d / "i18n" / "en.json", json.dumps(_englisch(), ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    return out


def _englisch() -> dict:
    """Übersetzungen für den Sprachumschalter des Dashboards (Vault: shellshock-live/i18n/en.json)."""
    from . import waffen
    d = dict(EN)
    for x in waffen.alle():
        if x.de and x.en and x.de != x.en:
            d.setdefault(x.de, x.en)
    return d


EN = {
    "Erstellt immer wieder die Lobby „4,08x XP farm“ (Abpraller, Wind hoch), wartet bis alle bereit sind, wirft Trödler raus, "
    "spielt die Runde mit Banden- und Windberechnung und drückt danach 3x-Tempo.":
        "Keeps creating the lobby “4,08x XP farm” (bouncy, high wind), waits until everyone is ready, kicks idlers, "
        "plays the round with bounce and wind calculation and presses 3x speed afterwards.",
    "🎯 XP-Runden farmen": "🎯 Farm XP rounds", "⏸️ Warten": "⏸️ Wait",
    "Lobby „4,08x XP farm“ erstellen, alle bereit, Runde spielen (Abpraller), danach neue Runde":
        "Create lobby “4,08x XP farm”, everyone ready, play the round (bouncy), then a new round",
    "Pause für die eingestellten Minuten": "Pause for the set minutes",
    "🔁 Neue Lobby": "🔁 New lobby", "Aktuelle Lobby/Runde verlassen und neu erstellen": "Leave the current lobby/round and create a new one",
    "▶️ Nicht mehr warten": "▶️ Stop waiting", "Trödler sofort rauswerfen": "Kick idlers right now",
    "Runden": "Rounds", "Schüsse": "Shots", "Treffer": "Hits", "XP letzte Runde": "XP last round",
    "Spieler in Lobby": "Players in lobby", "Bildschirm": "Screen", "Waffe": "Weapon", "Wind": "Wind",
    "Höchstens (Minuten)": "At most (minutes)", "0 = ohne Zeitgrenze": "0 = no time limit", "0 = unbegrenzt": "0 = unlimited",
    "Ablauf": "Flow", "Aufgaben": "Tasks", "Danach von vorn beginnen": "Start over afterwards",
    "Lobby (4,08x XP)": "Lobby (4,08x XP)", "Lobby-Name": "Lobby name", "Zugdauer": "Turn time", "Spieler": "Players",
    "Nur Freunde": "Friends only",
    "Aus = jeder aus eurer Farm-Gruppe kann beitreten (Lobby-Name sagt, worum es geht).":
        "Off = anyone from your farm group can join (the lobby name says what it is about).",
    "Nicht-Bereite rauswerfen nach": "Kick players who are not ready after", "Zählt erst, wenn die Lobby voll ist.": "Only counts once the lobby is full.",
    "Trödler rauswerfen": "Kick idlers", "Auch ohne volle Lobby starten nach": "Start even without a full lobby after",
    "0 = immer auf volle Lobby warten; sonst Spielerzahl auf die Anwesenden senken":
        "0 = always wait for a full lobby; otherwise lower the player count to those present",
    "Im Spiel": "In game", "Nach dem Kampf 3-fache Geschwindigkeit drücken": "Press 3x speed after the battle",
    "Automatisch zielen und schießen": "Aim and shoot automatically",
    "Eigener Spielername (genau wie im Spiel)": "Your player name (exactly as in the game)",
    "Damit erkennt der Bot den eigenen Panzer und zählt die Gegner richtig.": "Lets the bot find its own tank and count enemies correctly.",
    "Höchstens rechnen": "Max. calculation time", "Gründlich rechnen (feines Raster, mehr Härtetests)": "Calculate thoroughly (fine grid, more robustness tests)",
    "Zu Rundenbeginn Richtung Kartenrand fahren (lebt länger)": "Drive towards the map edge at round start (lives longer)",
    "Zu einem besseren Platz fahren, wenn von hier kein sicherer Bandenschuss geht": "Drive to a better spot if no safe bounce shot is possible from here",
    "Flugbahn nach jedem Schuss nachkalibrieren": "Recalibrate the trajectory after every shot",
    "Allgemein": "General", "Live-Bild ans Dashboard senden": "Send live image to the dashboard",
    "ShellShock Live selbst über Steam starten": "Start ShellShock Live via Steam automatically",
    "Stundenbericht per ntfy (Thema)": "Hourly report via ntfy (topic)", "leer = aus": "empty = off",
    "Optional: eigenes ntfy.sh-Thema für einen Push-Bericht zu jeder vollen Stunde. Leer = kein Bericht.":
        "Optional: your own ntfy.sh topic for a push report every full hour. Empty = no report.",
    "ShellShock Live offen?": "ShellShock Live open?", "Liste fertig": "List done", "Fertig": "Done",
    "Lobby erstellen → einstellen → bereit → Trödler raus → spielen → 3x-Tempo → von vorn":
        "Create lobby → configure → ready → kick idlers → play → 3x speed → repeat",
    "von vorn": "repeat", "Ende": "End",
    "Just Play – 4,08x XP farmen": "Just Play – farm 4,08x XP", "Erstellt endlos die 4,08x-Lobby und spielt die Runden.":
        "Endlessly creates the 4,08x lobby and plays the rounds.",
    "Mein Account": "My account", "Name": "Name", "Englisch": "English", "Familie": "Family", "Stufe": "Level",
    "Klasse": "Class", "Eignung": "Suitability", "Beschreibung": "Description",
    "4,08x Farm": "4,08x farm", "3,42x 1 gegen 1": "3,42x one on one", "1 gegen 1 – 3,42x XP (schnell)": "One on one – 3,42x XP (fast)",
    "Schnelles Duell (3,42x XP): nah heranfahren, Schuss in höchstens 5 Sekunden":
        "Fast duel (3,42x XP): drive close, shoot within 5 seconds",
    "Duell mit 3,42x XP: nah an den Gegner fahren, Schuss in höchstens 5 Sekunden, danach 3x-Tempo.":
        "Duel with 3,42x XP: drive close to the enemy, shoot within 5 seconds, then 3x speed.",
    "Schnelles 1 gegen 1 (Züge höchstens 5 Sekunden)": "Fast one on one (turns of at most 5 seconds)",
    "Nutzt die 3,42x-Lobby (Deathmatch, 2 Spieler, 600 LP), fährt nah an den Gegner und schießt sofort.":
        "Uses the 3,42x lobby (Deathmatch, 2 players, 600 HP), drives close to the enemy and shoots at once.",
    "1 gegen 1: Abstand zum Gegner": "One on one: distance to the enemy",
}


EN.update({
    "Bevor der Bot zum ersten Mal spielt, prüft der Assistent Steam, das Spiel, die Spielsprache und deinen Spielernamen.":
        "Before the bot plays for the first time, the assistant checks Steam, the game, the game language and your player name.",
    "Steam installieren": "Install Steam",
    "ShellShock Live läuft über Steam. Falls Steam fehlt: Seite öffnen, Steam installieren und mit deinem Konto anmelden.":
        "ShellShock Live runs on Steam. If Steam is missing: open the page, install Steam and sign in with your account.",
    "Das Dashboard erkennt die Installation automatisch.": "The dashboard detects the installation automatically.",
    "Steam-Seite öffnen": "Open Steam page",
    "ShellShock Live installieren": "Install ShellShock Live",
    "Öffnet Steam direkt bei ShellShock Live. Dort": "Opens Steam right at ShellShock Live. Click",
    "Installieren": "Install", "anklicken und warten, bis der Download fertig ist.": "there and wait until the download has finished.",
    "In Steam installieren": "Install in Steam",
    "Spielsprache auf Deutsch stellen": "Set the game language to German",
    "Der Bot liest die Texte im Spiel auf Deutsch.": "The bot reads the in-game texts in German.",
    "Spiel starten →": "Start the game →", "Sprache": "Language", "Deutsch": "German",
    "Danach das Spiel wieder schließen.": "Then close the game again.",
    "Spiel starten": "Start game", "Sprache ist Deutsch": "Language is German",
    "Deinen Spielernamen eintragen": "Enter your player name",
    "Genau so, wie er im Spiel über deinem Panzer steht. Daran erkennt der Bot seinen eigenen Panzer.":
        "Exactly as it appears above your tank in the game. The bot uses it to find its own tank.",
    "Spielername": "Player name", "Name wie im Spiel": "Name as in the game",
})
