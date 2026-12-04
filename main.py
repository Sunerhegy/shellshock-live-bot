"""ShellShock-Live-Bot – einziger Einstiegspunkt (Bot Control Center).

  main.py --game shellshock-live --account main --profile just_play   Bot-Lauf
  main.py --publish                  manifest, settings-schema, Preset, data/*.md erzeugen
  main.py --account main --dry-run   Trockenlauf: Einstellungen laden, Ablauf melden – kein Klick ins Spiel

Ablauf: Lobby „4,08x XP farm“ erstellen und einstellen → Bereit → Trödler nach 20 s raus (volle Lobby) →
spielen (Abpraller-Schüsse inkl. Wind) → nach dem Kampf 3x-Tempo → von vorn.
Fest im Code: nichts kaufen, keine Zahnräder/Gems ausgeben, nie Ranked.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from pathlib import Path

HIER = Path(__file__).resolve().parent
sys.path.insert(0, str(HIER))


def _dashboard_python() -> Path | None:
    """Python-Anbindung des Bot Control Centers finden. Der Installer legt den Bot nach <Dashboard>/bots/<spiel>."""
    kand = [HIER.parents[1] / "shared" / "python"]
    if os.environ.get("BCC_APP_ROOT"):
        kand.insert(0, Path(os.environ["BCC_APP_ROOT"]) / "shared" / "python")
    try:
        home = Path(os.environ.get("DASHBOARD_CONTROL_HOME") or Path.home() / ".bot-control-center")
        kand.append(Path(json.loads((home / "install.json").read_text(encoding="utf-8-sig"))["app_dir"]) / "shared" / "python")
    except Exception:
        pass
    return next((k for k in kand if (k / "dashboard_link.py").exists()), None)


_DP = _dashboard_python()
if _DP is None:
    print("FEHLER: Bot Control Center (Dashboard) nicht gefunden - bitte zuerst das Dashboard installieren.\n"
          "ERROR: Bot Control Center (dashboard) not found - please install the dashboard first.", file=sys.stderr)
    sys.exit(3)
sys.path.insert(0, str(_DP))
import kein_fenster

from sslbot import BOT_VERSION, SPIEL, beschreibung

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def _args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="ShellShock-Live-Bot (Bot Control Center)")
    ap.add_argument("--game", default=os.environ.get("DASHBOARD_GAME", SPIEL))
    ap.add_argument("--account", default=os.environ.get("DASHBOARD_ACCOUNT"))
    ap.add_argument("--profile", default=os.environ.get("DASHBOARD_PROFILE", "custom"))
    ap.add_argument("--config", default=os.environ.get("DASHBOARD_CONFIG"))
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    return ap.parse_args()


def main() -> int:
    a = _args()
    if a.publish:
        for p in beschreibung.veroeffentlichen():
            print(f"geschrieben: {p}", flush=True)
        print("PUBLISH: ok", flush=True)
        return 0

    from dashboard_link import DashboardLink
    beschreibung.veroeffentlichen()
    link = DashboardLink(a.game, a.account or "main", a.profile, BOT_VERSION, a.config).start()
    grund = "Beendet"
    try:
        if a.dry_run:
            liste = [x["id"] for x in (link.get("ablauf") or []) if isinstance(x, dict) and x.get("enabled")]
            link.update(status="running", activity="Trockenlauf", loop_node_id="fenster")
            link.log("info", "dry_run", f"Trockenlauf – Aufgaben: {liste or 'keine'} | Lobby: {link.get('lobby.name')} | "
                                        f"Spieler {link.get('lobby.spieler')} | Zugdauer {link.get('lobby.zugdauer')} | "
                                        f"Kick nach {link.get('lobby.kick_nach_s')} s | 3x-Tempo {link.get('spiel.tempo3')}")
            for node in liste:
                link.update(loop_node_id=node, activity=f"Trockenlauf: {node}")
                link.sleep(0.3)
            grund = "Trockenlauf fertig"
            return 0
        from sslbot.runner import Runner
        try:
            from sslbot import stundenbericht
            stundenbericht.starten(link)
        except Exception as e:
            link.log("debug", "bericht", f"Stundenbericht nicht gestartet: {e}")
        try:
            from sslbot import profil
            profil.starten(link)
        except Exception as e:
            link.log("debug", "profil", f"Schussprofile nicht gestartet: {e}")
        grund = Runner(link).run()
        return 0
    except KeyboardInterrupt:
        grund = "Abgebrochen"
        return 0
    except Exception as e:
        link.error(f"Absturz: {type(e).__name__}: {e}", recoverable=False)
        traceback.print_exc()
        grund = f"Absturz: {e}"
        return 1
    finally:
        link.finish(grund)


if __name__ == "__main__":
    sys.exit(main())
