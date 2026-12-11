"""
Noodnet - setprofielen: gedeelde, werkende instellingen per transceiver (https://github.com/ieddev/setprofielen).

Dezelfde lijst als AX25Chat (overgenomen uit ax25chat_setprofielen.py, alleen ophalen en gebruiken; Noodnet stuurt
geen meldingen terug). De lijst staat op ied.nl (WordPress-plugin Setprofielen). Noodnet:
- heeft een momentopname bij zich (setprofielen-meegeleverd.json naast dit bestand), zodat het zonder internet werkt.
  In een noodsituatie is er meestal geen internet: dan gebruikt Zoek mijn set gewoon die momentopname;
- haalt bij Zoek mijn set (en met de knop Lijst nu bijwerken) de nieuwste lijst op, met een korte wachttijd, en
  bewaart die naast de instellingen (setprofielen.json). Geen internet: dan de bewaarde lijst of de momentopname;
- laat Zoek mijn set de profielen voor de gevonden USB-apparaten als eerste proberen, en toont de tips
  (menu-instellingen op de set) bij de uitslag;
- vraagt (net als AX25Chat) of de gebruiker een werkende set met CAT anoniem wil delen. Er gaat NIETS vanzelf: pas na
  een klik op Ja of Nee gaat de melding naar ied.nl (stuur()), en vooraf staat op de pagina precies wat er meegaat.

Uit te zetten op het tabblad Radio onder Zoek mijn set (setprofielen_instellingen.json: "aan": false).
Bij het ophalen gaat alleen mee: programma en versie, platform (pi/linux) en een willekeurig installatienummer
(setprofielen-id.txt), zodat de beheerder van de lijst anoniem kan tellen hoeveel stations hem gebruiken.
Bij het delen: Hamlib-model, CAT-snelheid, handshake, PTT, mode, de naam van de geluidskaart, de USB-chip van de
CAT-poort (zonder serienummer), programma/versie/platform/Hamlib-versie en het installatienummer.
Nooit de roepnaam, de computernaam of een serienummer.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

MAP = os.path.dirname(os.path.abspath(__file__))
URL = os.environ.get("NOODNET_SETPROFIELEN_URL") or "https://ied.nl/wp-json/setprofielen/v1/alle"
AGENT = "Noodnet-setprofielen (+https://github.com/ieddev/noodnet)"
CACHE = os.path.join(MAP, "setprofielen.json")
ID_FILE = os.path.join(MAP, "setprofielen-id.txt")
MOMENTOPNAME = os.path.join(MAP, "setprofielen-meegeleverd.json")
INST_FILE = os.path.join(MAP, "setprofielen_instellingen.json")
GEDEELD_FILE = os.path.join(MAP, "setprofielen-gedeeld.json")
MELDING_URL = os.environ.get("NOODNET_SETPROFIELEN_MELDING_URL") or re.sub(r"/alle/?$", "/melding", URL)
BAUD = (1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200)
PC = os.environ.get("NOODNET_PC") == "1"
SYS = "/sys"
USB_APPARAAT = re.compile(r"^\d+-\d+(\.\d+)*$")          # 1-1.3 (een apparaat; 1-1.3:1.0 is een interface)
ZICHTBAAR = ("bevestigd", "goedgekeurd")

LAATSTE = {"tekst": "", "gelukt": None, "tijd": 0.0}      # uitkomst van het laatste ophalen (voor de pagina)


def _lees_json(pad):
    try:
        with open(pad, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) and d.get("formaat") == 1 and isinstance(d.get("sets"), list) else None
    except (OSError, ValueError):
        return None


def _lees_los(pad):
    try:
        with open(pad, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def aan():
    """Gebruikt Noodnet de setprofielen? Standaard ja."""
    return _lees_los(INST_FILE).get("aan", True) is not False


def delen():
    """Mag Noodnet vragen om werkende instellingen anoniem te delen? Standaard ja; versturen gebeurt toch pas na een
    klik van de gebruiker."""
    return _lees_los(INST_FILE).get("delen", True) is not False


def zet_aan(waarde, delen_=None):
    d = _lees_los(INST_FILE)
    d["aan"] = bool(waarde)
    if delen_ is not None:
        d["delen"] = bool(delen_)
    tmp = INST_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, INST_FILE)


def _mtime(pad):
    try:
        return os.path.getmtime(pad)
    except OSError:
        return 0


def lijst():
    """De lijst die Noodnet gebruikt: de opgehaalde (als die niet ouder is dan de momentopname), anders de
    momentopname. Uit: een lege lijst. Geeft (data, bron) met bron 'opgehaald', 'meegeleverd' of ''."""
    leeg = {"formaat": 1, "versie": 0, "sets": []}
    if not aan():
        return leeg, ""
    cache, mee = _lees_json(CACHE), _lees_json(MOMENTOPNAME)
    if cache and (not mee or cache.get("_opgehaald", 0) >= _mtime(MOMENTOPNAME)):
        return cache, "opgehaald"
    if mee:
        return mee, "meegeleverd"
    return leeg, ""


def installatie():
    """Het willekeurige installatienummer (één keer gemaakt). Zegt niets over wie je bent."""
    try:
        with open(ID_FILE, encoding="utf-8") as f:
            nr = f.read().strip()
        if re.fullmatch(r"[0-9a-f]{32}", nr):
            return nr
    except OSError:
        pass
    import uuid
    nr = uuid.uuid4().hex
    try:
        with open(ID_FILE, "w", encoding="utf-8") as f:
            f.write(nr + "\n")
    except OSError:
        pass
    return nr


def platform():
    return "linux" if PC else "pi"


def versie():
    """De git-commit uit versie.txt van de installatie ('d10c18e'), of ''."""
    try:
        with open(os.path.join(MAP, "versie.txt"), encoding="utf-8") as f:
            return re.sub(r"[^\w.\-]", "", (f.read().split() or [""])[0])[:24]
    except OSError:
        return ""


def koppen():
    """De koppen voor de anonieme telling op de server."""
    v = versie()
    return {"X-Setprofielen-Programma": "Noodnet" + ("/" + v if v else ""),
            "X-Setprofielen-Platform": platform(), "X-Setprofielen-Installatie": installatie()}


def bijwerken(timeout=4):
    """De lijst ophalen van ied.nl (met If-None-Match: niets veranderd = niets downloaden). Geeft (gelukt, tekst)."""
    if not aan():
        return False, "Setprofielen staan uit."
    cache = _lees_json(CACHE)
    kop = {"User-Agent": AGENT, "Accept": "application/json", **koppen()}
    if cache and cache.get("_etag"):
        kop["If-None-Match"] = cache["_etag"]
    try:
        req = urllib.request.Request(URL, headers=kop)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
            etag = r.headers.get("ETag", "")
        if not (isinstance(data, dict) and data.get("formaat") == 1 and isinstance(data.get("sets"), list)):
            raise ValueError("onverwacht antwoord")
        data["_etag"], data["_opgehaald"] = etag, time.time()
        tmp = CACHE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, CACHE)
        tekst, gelukt = f"Setprofielen opgehaald: versie {data.get('versie')}, {len(data['sets'])} sets.", True
    except urllib.error.HTTPError as fout:
        if fout.code == 304 and cache:
            cache["_opgehaald"] = time.time()
            with open(CACHE, "w", encoding="utf-8") as f:
                json.dump(cache, f, ensure_ascii=False)
            tekst, gelukt = f"Setprofielen zijn bij (versie {cache.get('versie')}).", True
        else:
            tekst, gelukt = f"Setprofielen ophalen lukte niet (HTTP {fout.code}); de bewaarde lijst wordt gebruikt.", False
    except (OSError, ValueError) as fout:
        reden = getattr(fout, "reason", fout)
        tekst, gelukt = f"Setprofielen ophalen lukte niet (geen internet? {reden}); de bewaarde lijst wordt gebruikt.", False
    LAATSTE.update(tekst=tekst, gelukt=gelukt, tijd=time.time())
    return gelukt, tekst


# ---------------------------------------------------------------------------
# USB-kenmerk van een seriële poort ('10c4:ea60 Silicon Labs CP2102N ... usb-Silicon_Labs_..._IC-9700_...-if00-port0')
# ---------------------------------------------------------------------------

def _sys_lees(map_, bestand):
    try:
        with open(os.path.join(map_, bestand), encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def _usb_apparaat(sysfs_pad):
    """Het USB-apparaat ('1-1.3') waar dit sysfs-pad onder valt, of ''."""
    try:
        echt = os.path.realpath(sysfs_pad)
    except OSError:
        return ""
    for deel in reversed(echt.split(os.sep)):
        if USB_APPARAAT.match(deel):
            return deel
    return ""


def usb_kenmerk(pad):
    """VID:PID, fabrikant en product uit /sys, plus de naam van de poort (bij een Icom staat daar het model in).
    '' als onbekend. Nooit een fout: Zoek mijn set mag hier niet op vastlopen."""
    try:
        naam = os.path.basename(pad)
        tty = os.path.basename(os.path.realpath(pad))
        app = _usb_apparaat(os.path.join(SYS, "class", "tty", tty, "device"))
        if app:
            d = os.path.join(SYS, "bus", "usb", "devices", app)
            vid, pid = _sys_lees(d, "idVendor"), _sys_lees(d, "idProduct")
            tekst = " ".join(x for x in (_sys_lees(d, "manufacturer"), _sys_lees(d, "product")) if x)
            if vid:
                return " ".join(x for x in (f"{vid}:{pid}", tekst, naam) if x)
        # /sys gaf niets: VID:PID afleiden uit de chipnaam in de by-id-naam
        n = naam.lower()
        for chip, vp in (("cp2105", "10c4:ea70"), ("cp2108", "10c4:ea71"), ("cp210", "10c4:ea60"),
                         ("ft232r", "0403:6001"), ("ft231x", "0403:6015"), ("pl2303", "067b:2303")):
            if chip in n:
                return f"{vp} {naam}"
        return ""
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Zoeken in de lijst (dezelfde regels als de server, zie docs/API.md in ieddev/setprofielen)
# ---------------------------------------------------------------------------

def _platforms(p):
    return {"pi": ("alle", "linux", "pi"), "linux": ("alle", "linux")}.get(p, ("alle",))


def _versie_ok(minimaal, heeft):
    if not minimaal or not heeft:
        return True
    getal = lambda v: [int(x) for x in re.findall(r"\d+", v)[:3]]
    return getal(heeft) >= getal(minimaal)


def _usb_past(kenmerk, u):
    """Past het USB-kenmerk van een set ({vid_pid, naam}) bij dit apparaat ('10c4:ea60 ... IC-9700 ...')?"""
    tekst = (kenmerk or "").lower()
    vp = (u.get("vid_pid") or "").lower()
    if not vp or not (tekst.startswith(vp + " ") or tekst == vp):
        return False
    naam = (u.get("naam") or "").strip().lower()
    if not naam:
        return True
    plat = lambda x: re.sub(r"[\s\-_]", "", x)
    return naam in tekst or plat(naam) in plat(tekst)


def sets_voor(kenmerk, data=None):
    """De sets uit de lijst die bij dit USB-apparaat passen (sets die alleen HF hebben niet: Noodnet is 2 m)."""
    data = data or lijst()[0]
    return [s for s in data.get("sets", []) if not s.get("alleen_hf")
            and any(_usb_past(kenmerk, u) for u in s.get("usb", []))]


def _score(p, eigen):
    status = {"goedgekeurd": 3000, "bevestigd": 2000}.get(p.get("status"), 1000)
    precies = 500 if p.get("platform") == eigen else (250 if eigen == "pi" and p.get("platform") == "linux" else 0)
    return status + precies + min(400, 10 * int(p.get("werkt", 0))) - min(900, 20 * int(p.get("mislukt", 0)))


def profielen_voor(kenmerk, hamlib="", data=None, eigen=None):
    """[(profiel, set)] voor dit USB-apparaat, beste eerst (alleen bevestigd/goedgekeurd, eigen platform, Hamlib,
    met CAT; PTT via RTS/DTR of VOX valt weg: Noodnet zoekt hier alleen CAT)."""
    eigen = eigen or platform()
    uit = []
    for s in sets_voor(kenmerk, data):
        for p in s.get("profielen", []):
            if p.get("status") in ZICHTBAAR and p.get("platform") in _platforms(eigen) \
                    and _versie_ok(p.get("hamlib_min", ""), hamlib) and int(p.get("cat_model") or 0) > 0 \
                    and p.get("ptt_methode") == "CAT":
                uit.append((p, s))
    uit.sort(key=lambda x: (-_score(x[0], eigen), x[0].get("id", 0)))
    return uit


def rondes(kenmerk, hamlib="", data=None):
    """Wat Zoek mijn set eerst probeert: [(hamlib-model, baud, handshake)] uit de profielen, zonder dubbele."""
    uit = []
    for p, _ in profielen_voor(kenmerk, hamlib, data):
        r = (int(p["cat_model"]), int(p["cat_baud"]), "geen" if p.get("cat_handshake") == "geen" else "")
        if r not in uit:
            uit.append(r)
    return uit


def beste(kenmerk, model, baud, handshake="", hamlib="", data=None):
    """Het profiel (met zijn set) dat past bij wat Zoek mijn set vond. Zonder passend profiel: (None, set) als precies
    één set met dit model bij het apparaat past, anders (None, None)."""
    lijst_ = profielen_voor(kenmerk, hamlib, data)
    passend = [(p, s) for p, s in lijst_ if int(p["cat_model"]) == int(model) and int(p["cat_baud"]) == int(baud)
               and (p.get("cat_handshake") or "") == (handshake or "")]
    if not passend:
        passend = [(p, s) for p, s in lijst_ if int(p["cat_model"]) == int(model)]
    if passend:
        return passend[0]
    sets = [s for s in sets_voor(kenmerk, data) if int(s.get("hamlib_model") or 0) == int(model)]
    return (None, sets[0]) if len(sets) == 1 else (None, None)


def tips_voor_model(model, data=None):
    """De tips (menu-instellingen) van de set met dit Hamlib-model, of ''."""
    data = data or lijst()[0]
    for s in data.get("sets", []):
        if int(s.get("hamlib_model") or 0) == int(model or 0) and s.get("tips"):
            return s["tips"]
    return ""


def vul_rig(rig, data=None):
    """Sets die Noodnet zelf nog niet kent (nieuw in de lijst, met 2 m) toevoegen aan rig.MODEL_NAAM, zodat de
    uitslag een naam toont. Wat in de code staat, gaat voor."""
    data = data or lijst()[0]
    for s in data.get("sets", []):
        model = int(s.get("hamlib_model") or 0)
        if model and model not in rig.MODEL_NAAM and not s.get("alleen_hf"):
            rig.MODEL_NAAM[model] = f"{s.get('merk', '')} {s.get('model', '')}".strip()


# ---------------------------------------------------------------------------
# Sets zonder CAT (DigiRig, losse geluidskaart, PTT-kabel): Noodnet weet niet welke set eraan hangt, de gebruiker zegt het
# ---------------------------------------------------------------------------

AANSLUITINGEN = {"digirig": "DigiRig", "geluidskaart": "USB-geluidskaart (VOX)", "anders": "PTT-kabel (RTS/DTR)"}


def setnaam(s):
    return f"{s.get('merk', '')} {s.get('model', '')}".strip()


def sets_keuze(data=None):
    """['Merk Model'] voor de keuzelijst 'Welke set hangt eraan?': alle sets met een merk en 2 m (niet alleen HF).
    Op naam, niet op nummer: de meegeleverde lijst kan andere nummers hebben dan ied.nl."""
    data = data or lijst()[0]
    return sorted({setnaam(s) for s in data.get("sets", []) if s.get("merk") and not s.get("alleen_hf")}, key=str.lower)


def _zelfde_set(naam, s):
    n = re.sub(r"\s+", " ", (naam or "")).strip().lower()
    return bool(n) and n in (setnaam(s).lower(), str(s.get("model") or "").lower())


def zonder_cat(aansluiting, data=None, eigen=None):
    """[(profiel, set)] van sets zonder CAT voor deze aansluiting (bevestigd/goedgekeurd, eigen platform), beste eerst."""
    data = data or lijst()[0]
    eigen = eigen or platform()
    uit = []
    for s in data.get("sets", []):
        for p in s.get("profielen", []):
            if int(p.get("cat_model") or 0) == 0 and p.get("aansluiting") == aansluiting \
                    and p.get("status") in ZICHTBAAR and p.get("platform") in _platforms(eigen):
                uit.append((p, s))
    uit.sort(key=lambda x: (-_score(x[0], eigen), setnaam(x[1]).lower()))
    return uit


def profiel_zonder_cat(naam, aansluiting, data=None):
    """Het beste profiel voor de set met deze naam ('Baofeng UV-5R' of 'UV-5R') en deze aansluiting, of None."""
    return next((p for p, s in zonder_cat(aansluiting, data) if _zelfde_set(naam, s)), None)


def tips_voor_naam(naam, data=None):
    """De tips (menu-instellingen) van de set met deze naam, of ''."""
    data = data or lijst()[0]
    return next((s.get("tips") or "" for s in data.get("sets", []) if _zelfde_set(naam, s)), "")


def omschrijving():
    """Eén regel voor de pagina: welke lijst, hoe oud."""
    if not aan():
        return "uit"
    data, bron = lijst()
    if not bron:
        return "geen lijst"
    aantal = sum(len(s.get("profielen", [])) for s in data.get("sets", []))
    datum = (data.get("bijgewerkt") or "")[:10]
    return (f"{'opgehaald van ied.nl' if bron == 'opgehaald' else 'meegeleverd met deze versie'}"
            f"{', bijgewerkt ' + datum if datum else ''}: {len(data.get('sets', []))} sets, {aantal} profielen")


# ---------------------------------------------------------------------------
# Delen: na een test, alleen met toestemming (overgenomen uit AX25Chat)
# ---------------------------------------------------------------------------

def schoon_usb(kenmerk):
    """Het USB-kenmerk zonder serienummer (dat zou een apparaat herkenbaar maken)."""
    k = re.sub(r"_(?=[A-Za-z]*\d)[0-9A-Za-z]{8,}(?=[_-]|$)", "", kenmerk or "")
    k = re.sub(r"\b[0-9A-Fa-f]{12,}\b", "", k)                       # losse lange serienummers
    return re.sub(r"\s+", " ", k).strip()[:200]


def melding(r, usb_kenmerk="", hamlib="", aansluiting=""):
    """Wat er naar ied.nl zou gaan voor de instellingen r (radio_instellingen.json). Geeft (melding of None, reden).
    De uitkomst ('werkt'/'mislukt') vult stuur() in. Een set zonder CAT (aansluiting digirig/geluidskaart/anders)
    gaat mee met de naam van de set die de gebruiker koos of intypte (r['set_type'])."""
    if aansluiting in AANSLUITINGEN and r.get("ptt_methode") != "CAT":
        set_type = re.sub(r"\s+", " ", str(r.get("set_type") or "")).strip()[:60]
        try:
            tx = max(0, min(2000, int(r.get("txdelay_ms") or 300)))
        except (TypeError, ValueError):
            tx = 300
        m = {"installatie": installatie(), "programma": "Noodnet", "versie": versie(), "platform": platform(),
             "hamlib": hamlib or "", "usb": schoon_usb(usb_kenmerk) if aansluiting == "digirig" else "", "yaesu_id": "",
             "profiel": {"cat_model": 0, "cat_baud": 0, "cat_handshake": "", "aansluiting": aansluiting,
                         "ptt_methode": "VOX" if aansluiting == "geluidskaart" else (r.get("ptt_methode") or "RTS"),
                         "ptt_letter": "", "cat_mode": "", "modem": "1200", "txdelay_ms": tx,
                         "geluid": re.sub(r"\s+", " ", str(r.get("geluidskaart") or ""))[:60]}}
        if set_type:
            m["set_naam"] = set_type          # de server zoekt de set op merk + model of alleen model
        return m, ""
    if not (r.get("ptt_methode") == "CAT" and r.get("cat_model") and r.get("cat_poort")):
        return None, "Delen kan bij een set met CAT, of met een DigiRig, losse geluidskaart of PTT-kabel."
    try:
        model, baud = int(r.get("cat_model") or 0), int(r.get("cat_baud") or 0)
    except (TypeError, ValueError):
        return None, "De CAT-instellingen zijn onvolledig."
    if baud not in BAUD:
        return None, f"CAT-snelheid {baud} kan niet gedeeld worden."
    return {
        "installatie": installatie(),
        "programma": "Noodnet", "versie": versie(), "platform": platform(), "hamlib": hamlib or "",
        "usb": schoon_usb(usb_kenmerk), "yaesu_id": "",
        "profiel": {"cat_model": model, "cat_baud": baud,
                    "cat_handshake": "geen" if r.get("cat_handshake") == "geen" else "",
                    "ptt_methode": "CAT", "ptt_letter": "",
                    "cat_mode": "FM" if r.get("cat_mode") == "FM" else "PKTFM",
                    "modem": "1200", "txdelay_ms": 300,                 # Noodnet: altijd 1200 Bd, TXDELAY 30 (300 ms)
                    "geluid": re.sub(r"\s+", " ", str(r.get("geluidskaart") or ""))[:60]},
    }, ""


VAST = ("cat_model", "cat_baud", "cat_handshake", "aansluiting", "ptt_methode", "ptt_letter", "cat_mode", "modem")


def _sleutel(m):
    """Waaraan Noodnet herkent dat deze instellingen al gedeeld zijn (alleen wat vast ligt)."""
    p = m.get("profiel", {}) if isinstance(m, dict) else {}
    return "v2|" + json.dumps({k: p.get(k) or "" for k in VAST}, sort_keys=True) + \
        (f"|{m['set_naam'].lower()}" if m.get("set_naam") else "")


def gedeeld(m):
    """Eerder gedeeld voor precies deze instellingen? Geeft {'uitkomst', 'tijd', 'status'} of None."""
    if not m:
        return None
    x = _lees_los(GEDEELD_FILE).get(_sleutel(m))
    return x if isinstance(x, dict) else None


def stuur(m, uitkomst, timeout=8):
    """De melding versturen (alleen na de klik van de gebruiker). Geeft (gelukt, tekst)."""
    if not delen():
        return False, "Delen staat uit (Radio → Zoek mijn set → Setprofielen)."
    if uitkomst not in ("werkt", "mislukt"):
        return False, "Ongeldige keuze."
    if m.get("profiel", {}).get("cat_model") == 0 and not m.get("set_naam"):
        return False, "Zeg eerst welke set er aan de DigiRig, geluidskaart of PTT-kabel hangt."
    body = dict(m, uitkomst=uitkomst)
    kop = {"User-Agent": AGENT, "Accept": "application/json", "Content-Type": "application/json", **koppen()}
    try:
        req = urllib.request.Request(MELDING_URL, data=json.dumps(body).encode("utf-8"), headers=kop, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            antw = json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as fout:
        try:
            reden = json.loads(fout.read().decode("utf-8")).get("fout") or ""
        except (OSError, ValueError, AttributeError):
            reden = ""
        return False, f"Delen lukte niet (HTTP {fout.code}{': ' + reden if reden else ''})."
    except (OSError, ValueError) as fout:
        return False, f"Delen lukte niet (geen internet? {getattr(fout, 'reason', fout)}). Probeer het later nog eens."
    if not isinstance(antw, dict) or not antw.get("ok"):
        return False, "Delen lukte niet: " + str((antw or {}).get("fout") or "onverwacht antwoord")
    d = _lees_los(GEDEELD_FILE)
    d[_sleutel(m)] = {"uitkomst": uitkomst, "tijd": time.time(), "status": antw.get("status") or ""}
    try:
        with open(GEDEELD_FILE, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
    except OSError:
        pass
    return True, antw.get("uitleg") or "Dank je, je melding is ontvangen."
