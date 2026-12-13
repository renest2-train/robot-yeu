#!/usr/bin/env python3
"""Robot Yeu Continent : alerte quand une place se libère sur les traversées surveillées.

Usage :
  robot_yeu.py            vérifie une fois (lancé toutes les 2 min par launchd)
  robot_yeu.py --status   affiche l'état actuel sans notifier
  robot_yeu.py --test     affiche l'état + envoie une notification de test
  robot_yeu.py --boucle N vérifie toutes les minutes pendant N minutes (serveur)
"""
import datetime
import json
import os
import platform
import subprocess
import sys
import tempfile
import urllib.parse

# ---------------------------------------------------------------- réglages
DATE = "20270103"                         # dim. 3 janvier 2027
HEURES = {"900": "09h00", "1430": "14h30"}  # traversées surveillées (heure_depart -> libellé)
ID_VOYAGE = "1VERS2.1VERS2-CARGO.1VERS2-NGV"  # Trajet simple départ Yeu -> Fromentine
LIBELLE = "Trajet Simple départ Yeu"
FIN = datetime.datetime(2027, 1, 3, 14, 30)  # après ça le robot ne fait plus rien
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "__TOPIC__")
SEUIL_ALERTE_ERREURS = 10                 # 10 échecs d'affilée -> une alerte
INTERVALLE = 60                           # secondes entre deux vérifications (mode --boucle)

BASE = "https://resa3.yeu-continent.fr"
URL_RESA = BASE + "/"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
DOSSIER = os.path.dirname(os.path.abspath(__file__))
ETAT = os.path.join(DOSSIER, "etat.json")
DEBUG = "--debug" in sys.argv


def log(msg):
    print(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


# ---------------------------------------------------------------- accès au site
class Site:
    def __init__(self):
        fd, self.jar = tempfile.mkstemp(prefix="yeu_cookies_")
        os.close(fd)
        self.server = None

    def get(self, url, ajax=False):
        cmd = ["curl", "-sS", "-L", "--compressed", "--max-time", "25", "-A", UA,
               "-H", "Accept-Language: fr-FR,fr;q=0.9",
               "-b", self.jar, "-c", self.jar,
               "-w", "\n__HTTP_STATUS__%{http_code}"]
        if ajax:
            cmd += ["-H", "Accept: application/json, text/javascript, */*; q=0.01",
                    "-H", "X-Requested-With: XMLHttpRequest",
                    "-e", URL_RESA]
        else:
            cmd += ["-H", "Accept: text/html,application/xhtml+xml,*/*;q=0.8"]
        r = subprocess.run(cmd + [url], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"curl {r.returncode}: {r.stderr.strip()[:200]}")
        body, _, status = r.stdout.rpartition("\n__HTTP_STATUS__")
        if not status.startswith("2"):
            raise RuntimeError(f"HTTP {status} : {body.strip()[:200]!r}")
        return body

    def ws(self, func, **params):
        import time
        q = {"func": func, **params}
        if self.server:
            q["server_celya"] = self.server
        q["_"] = int(time.time() * 1000)
        texte = self.get(BASE + "/ws/?&" + urllib.parse.urlencode(q), ajax=True)
        if DEBUG:
            log(f"  {func} -> {texte.strip()[:150]!r}")
        try:
            data = json.loads(texte.lstrip("﻿ \r\n\t"))
        except ValueError:
            raise RuntimeError(f"réponse non-JSON à « {func} » : {texte.strip()[:300]!r}")
        bilan = data.get("bilan") or {}
        if bilan and bilan.get("succes") is False:
            raise RuntimeError(f"{func}: {bilan.get('message_internaute') or bilan.get('message_interne')}")
        return data

    def horaires(self):
        import re
        html = self.get(URL_RESA)
        m = re.search(r"local_server\s*=\s*'([^']+)'", html)
        self.server = m.group(1) if m else None
        if DEBUG:
            with open(self.jar) as f:
                cookies = [l.split("\t")[5] for l in f if l.count("\t") >= 6]
            log(f"  page d'accueil : {len(html)} car., server={self.server}, cookies={cookies}")
        self.ws("get_session_resa")
        self.ws("liste_voyages")
        self.ws("set_voyage_session", num_voyage=0, id_voyage=ID_VOYAGE,
                libelle=LIBELLE, avec_vehicules=0)
        self.ws("liste_dates", num_voyage=0)
        self.ws("set_date_depart", num_voyage=0, num_passage=0, date_depart=DATE)
        data = self.ws("liste_horaires", num_voyage=0, num_passage=0)
        return data.get("liste_horaires") or []

    def close(self):
        try:
            os.remove(self.jar)
        except OSError:
            pass


def lire_dispos():
    """Renvoie {"09h00": nb_places, "14h30": nb_places}."""
    site = Site()
    try:
        liste = site.horaires()
    finally:
        site.close()
    dispos = {}
    for h in liste:
        if h.get("date_depart") == DATE and str(h.get("heure_depart")) in HEURES:
            dispos[HEURES[str(h["heure_depart"])]] = int(h.get("places_dispos") or 0)
    manquantes = [v for v in HEURES.values() if v not in dispos]
    if manquantes:
        raise RuntimeError(f"traversée(s) introuvable(s) dans la réponse : {', '.join(manquantes)}")
    return dispos


# ---------------------------------------------------------------- notifications
def notifier(titre, message, urgent=True):
    # 1) téléphone via ntfy
    if NTFY_TOPIC and NTFY_TOPIC != "__TOPIC__":
        payload = json.dumps({
            "topic": NTFY_TOPIC, "title": titre, "message": message,
            "priority": 5 if urgent else 3, "tags": ["ferry"],
            "click": URL_RESA,
        })
        r = subprocess.run(["curl", "-sS", "--max-time", "15", "-H", "Content-Type: application/json",
                            "-d", payload, "https://ntfy.sh/"], capture_output=True, text=True)
        if r.returncode != 0:
            log(f"ntfy en échec : {r.stderr.strip()[:200]}")
    # 2) le Mac
    if platform.system() == "Darwin":
        t = titre.replace('"', "'")
        m = message.replace('"', "'")
        subprocess.run(["osascript", "-e",
                        f'display notification "{m}" with title "{t}" sound name "Glass"'])
        if urgent:
            subprocess.Popen(["osascript", "-e",
                              f'display alert "{t}" message "{m}" as critical'],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["open", URL_RESA])


# ---------------------------------------------------------------- état
def charger_etat():
    try:
        with open(ETAT) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"dispos": {}, "erreurs": 0}


def sauver_etat(etat):
    with open(ETAT, "w") as f:
        json.dump(etat, f)


def resume(dispos):
    return ", ".join(f"{h} : {n} place(s)" if n > 0 else f"{h} : complet" for h, n in dispos.items())


# ---------------------------------------------------------------- main
def verifier(mode):

    if datetime.datetime.now() > FIN and mode == "":
        return

    etat = charger_etat()
    try:
        dispos = lire_dispos()
    except Exception as e:  # noqa: BLE001
        etat["erreurs"] = etat.get("erreurs", 0) + 1
        log(f"erreur ({etat['erreurs']}) : {e}")
        if etat["erreurs"] == SEUIL_ALERTE_ERREURS:
            notifier("Robot Yeu : problème",
                     f"Impossible de lire le site ({SEUIL_ALERTE_ERREURS} essais ratés d'affilée) : {e}",
                     urgent=False)
        sauver_etat(etat)
        # Sur GitHub, chaque passage repart de zéro : on fait échouer le run
        # pour que GitHub envoie un e-mail « Run failed ».
        if mode or os.environ.get("GITHUB_ACTIONS") == "true":
            sys.exit(1)
        return

    log(resume(dispos))

    if mode == "--status":
        return
    if mode == "--test":
        notifier("Robot Yeu : test OK",
                 f"Surveillance du 3 janv. depuis Yeu. Actuellement {resume(dispos)}.", urgent=False)
        etat["dispos"] = dispos
        etat["erreurs"] = 0
        sauver_etat(etat)
        return

    avant = etat.get("dispos", {})
    liberees = [h for h, n in dispos.items() if n > 0 and avant.get(h, 0) <= 0]
    if liberees:
        details = ", ".join(f"{h} ({dispos[h]} place{'s' if dispos[h] > 1 else ''})" for h in liberees)
        notifier("⛴️ Place dispo Yeu → Fromentine !",
                 f"Dim. 3 janvier : {details}. Réserve vite !")
    if etat.get("erreurs", 0) >= SEUIL_ALERTE_ERREURS:
        notifier("Robot Yeu : de nouveau OK", resume(dispos), urgent=False)

    etat["dispos"] = dispos
    etat["erreurs"] = 0
    sauver_etat(etat)


def main():
    args = [a for a in sys.argv[1:] if a != "--debug"]
    mode = args[0] if args else ("--status" if DEBUG else "")
    if mode == "--boucle":
        # Mode serveur : vérifie toutes les minutes pendant N minutes
        import time
        duree = float(args[1]) if len(args) > 1 else 50
        fin_boucle = time.time() + duree * 60
        while True:
            try:
                verifier("")
            except Exception as e:  # noqa: BLE001
                log(f"erreur inattendue : {e}")
            if time.time() + INTERVALLE > fin_boucle:
                break
            time.sleep(INTERVALLE)
        return
    verifier(mode)


if __name__ == "__main__":
    main()
