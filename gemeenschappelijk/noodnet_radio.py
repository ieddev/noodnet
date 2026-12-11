"""
noodnet_radio.py - gedeeld door de beheerpagina's van steunpunt en eindpost.

  - geluidskaarten en seriële poorten van deze Pi vinden
  - direwolf.conf maken (geluidskaart, PTT, roepnaam)
  - ~/.reticulum/config maken voor de RNodes van een steunpunt
  - status van de wifi-hotspot en de netwerkkabel

Alleen standaard-Python. Bestanden met instellingen staan in de map van het
script (~/noodnet); de gemaakte configuraties worden overschreven, met eerst
een reservekopie.
"""

import glob
import html
import json
import os
import re
import subprocess
import sys
import time

import noodnet_rig as rig
import noodnet_setprofielen as sp

e = html.escape

MAP = os.path.dirname(os.path.abspath(__file__))
RADIO_FILE = os.path.join(MAP, "radio_instellingen.json")
DIREWOLF_CONF = os.path.join(MAP, "direwolf.conf")
HOTSPOT_FILE = os.path.join(MAP, "hotspot.json")
PC = os.environ.get("NOODNET_PC") == "1"          # laptop/pc in plaats van een Raspberry Pi
RNS_DIR = os.path.expanduser(os.environ.get("NOODNET_RNS_DIR", "~/.reticulum"))
RNS_CONFIG = os.path.expanduser(os.environ.get("NOODNET_RNS_CONFIG", os.path.join(RNS_DIR, "config")))
SYSTEMCTL = os.environ.get("NOODNET_SYSTEMCTL", "systemctl")
JOURNALCTL = os.environ.get("NOODNET_JOURNALCTL", "journalctl")
ASOUND_CARDS = os.environ.get("NOODNET_ASOUND_CARDS", "/proc/asound/cards")
SERIAL_BY_ID = os.environ.get("NOODNET_SERIAL_BY_ID", "/dev/serial/by-id")
NMCLI = os.environ.get("NOODNET_NMCLI", "nmcli")

STANDAARD = {"geluidskaart": "", "ptt_poort": "", "ptt_methode": "RTS",
             "cat_model": 0, "cat_poort": "", "cat_baud": 0, "cat_watt": None, "cat_mode": "PKTFM",
             "rnode_433": "", "rnode_868": "", "txpower_433": 10, "txpower_868": 14}


def lees(pad, standaard=None):
    try:
        with open(pad, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return standaard


def schrijf(pad, data):
    tmp = pad + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, pad)


def instellingen():
    r = dict(STANDAARD)
    r.update(lees(RADIO_FILE, {}) or {})
    if str(r.get("ptt_methode", "")).startswith("CAT:"):        # oude notatie (CAT:3081 op de PTT-poort)
        r["cat_model"] = int(r["ptt_methode"].split(":", 1)[1] or 0)
        r["cat_poort"] = r.get("cat_poort") or r.get("ptt_poort", "")
        r["cat_baud"] = r.get("cat_baud") or 19200
        r["ptt_methode"] = "CAT"
    if r.get("cat_vermogen") and not r.get("cat_watt"):     # korte tijd in procenten (nov 2026); ingevuld als watt
        r["cat_watt"] = r.pop("cat_vermogen")
    r.pop("cat_vermogen", None)
    return r


def reservekopie(pad):
    if os.path.exists(pad):
        kopie = pad + ".bak-" + time.strftime("%Y%m%d-%H%M%S")
        with open(pad, "rb") as a, open(kopie, "wb") as b:
            b.write(a.read())
        return kopie
    return None


# ---------------------------------------------------------------------------
# Hardware vinden
# ---------------------------------------------------------------------------

def geluidskaarten():
    """[(id, beschrijving)] uit /proc/asound/cards, USB-kaarten eerst."""
    uit = []
    try:
        for regel in open(ASOUND_CARDS, encoding="utf-8"):
            m = re.match(r"^\s*(\d+)\s+\[(\S+)\s*\]:\s*(.*)$", regel)
            if m:
                uit.append((m.group(2), m.group(3).strip()))
    except OSError:
        pass
    uit.sort(key=lambda k: (0 if "USB" in k[1] else 1, k[0]))
    return uit


def seriele_poorten():
    """[(pad, korte naam)] uit /dev/serial/by-id (blijft gelijk na herstart, anders dan ttyUSB0)."""
    uit = []
    for pad in sorted(glob.glob(os.path.join(SERIAL_BY_ID, "*"))):
        naam = os.path.basename(pad)
        kort = re.sub(r"^usb-", "", naam)
        # Lange serienummers inkorten tot de laatste 4 tekens: twee gelijke RNodes blijven zo te onderscheiden
        kort = re.sub(r"_([0-9A-Fa-f]{6,})", lambda m: " …" + m.group(1)[-4:], kort)
        try:
            doel = os.path.basename(os.path.realpath(pad))
        except OSError:
            doel = ""
        kort += {"A": "  [poort A]", "B": "  [poort B]"}.get(_poortletter(naam), "")
        uit.append((pad, f"{kort}  ({doel})" if doel else kort))
    return uit


def _poortletter(naam):
    """'A' of 'B' voor sets/kabels met twee USB-poorten.
    Icom IC-9700: twee CP2102N-chips, naam eindigt op _A-if00 / _B-if00.
    Yaesu SCU-17: een CP2105 met if00 (A) en if01 (B)."""
    m = re.search(r"_([AB])-if0\d", naam)
    if m:
        return m.group(1)
    if "-if00" in naam and "cp2105" in naam.lower():
        return "A"
    if "-if01" in naam:
        return "B"
    return ""


# ---------------------------------------------------------------------------
# Sets zonder CAT: DigiRig herkennen, en welke set eraan hangt (voor de setprofielen)
# ---------------------------------------------------------------------------

CMEDIA = ("c-media", "cm108", "cm119", "usb audio device", "usb pnp sound")


def _kaart_nummer(kaart):
    """'Device' -> 2 (nummer in /proc/asound/cards), of None."""
    try:
        for regel in open(ASOUND_CARDS, encoding="utf-8"):
            m = re.match(r"^\s*(\d+)\s+\[(\S+)\s*\]", regel)
            if m and m.group(2) == kaart:
                return int(m.group(1))
    except OSError:
        pass
    return None


def _hub(sysfs_pad):
    """Het USB-hubje waar dit apparaat aan hangt ('1-1.3' voor '1-1.3.2'), of ''."""
    app = sp._usb_apparaat(sysfs_pad)
    return app.rsplit(".", 1)[0] if "." in app else ""


def is_digirig(pad, kaart):
    """Is deze seriële poort (met deze geluidskaart) een DigiRig? Een Silicon Labs CP210x-chip (geen Icom, geen Yaesu
    CP2105) en een C-Media-geluidskaart, en als de USB-plek bekend is: allebei aan hetzelfde hubje (in de DigiRig)."""
    n = os.path.basename(pad).lower()
    if not pad or "cp2105" in n or "icom" in n or re.search(r"i[cd]-?\d{3,4}", n):
        return False
    if not ("cp210" in n or "silicon_labs" in n):
        return False
    beschrijving = dict(geluidskaarten()).get(kaart, "")
    if not any(c in (beschrijving + " " + (kaart or "")).lower() for c in CMEDIA):
        return False
    try:
        h1 = _hub(os.path.join(sp.SYS, "class", "tty", os.path.basename(os.path.realpath(pad)), "device"))
        nr = _kaart_nummer(kaart)
        h2 = _hub(os.path.join(sp.SYS, "class", "sound", f"card{nr}", "device")) if nr is not None else ""
    except OSError:
        h1 = h2 = ""
    return not (h1 and h2) or h1 == h2


def digirigs(overslaan=()):
    """[(poort, geluidskaart)] van de DigiRigs die er aan hangen (RNode-poorten en 'overslaan' niet)."""
    uit = []
    for pad, _ in seriele_poorten():
        if pad in overslaan:
            continue
        kaart = next((k for k, _ in geluidskaarten() if is_digirig(pad, k)), "")
        if kaart:
            uit.append((pad, kaart))
    return uit


def aansluiting(r):
    """Hoe een set zonder CAT aangesloten is: 'digirig', 'geluidskaart' (VOX) of 'anders' (PTT-kabel op RTS/DTR).
    '' bij CAT, of bij RTS op een Icom/Yaesu-poort (die sets hebben CAT; hun profiel hoort bij Zoek mijn set)."""
    if r.get("ptt_methode") not in ("RTS", "DTR"):
        return ""
    if not r.get("ptt_poort"):
        return "geluidskaart" if r.get("geluidskaart") else ""
    n = os.path.basename(r["ptt_poort"]).lower()
    if "cp2105" in n or "icom" in n or re.search(r"i[cd]-?\d{3,4}", n):
        return ""
    if r.get("aansluiting") in ("digirig", "anders"):
        return r["aansluiting"]
    return "digirig" if is_digirig(r["ptt_poort"], r.get("geluidskaart")) else "anders"


def html_welke_set(aansl, set_type="", bekend=True):
    """'Welke set hangt eraan?' bij een set zonder CAT: keuzelijst uit de setprofielen plus vrij invullen. Met
    bekend=True ook de sets waarvan iemand al werkende instellingen met deze aansluiting deelde, met hun tips."""
    try:
        sets = sp.sets_keuze() if sp.aan() else []
        prof = sp.zonder_cat(aansl) if sp.aan() and aansl in sp.AANSLUITINGEN else []
    except Exception:
        sets, prof = [], []
    met = sorted({sp.setnaam(x) for _, x in prof}, key=str.lower)
    gekozen = (set_type or "").lower()
    optie = lambda n: f"<option value='{e(n)}'{' selected' if n.lower() == gekozen else ''}>{e(n)}</option>"
    opties = "<option value=''>weet ik niet / staat er niet bij</option>"
    if met:
        opties += ("<optgroup label='Met werkende instellingen'>" + "".join(optie(n) for n in met) +
                   "</optgroup><optgroup label='Andere sets'>" + "".join(optie(n) for n in sets if n not in met) +
                   "</optgroup>")
    else:
        opties += "".join(optie(n) for n in sets)
    getypt = "" if any(n.lower() == gekozen for n in sets) else (set_type or "")
    uitleg = ""
    if bekend and prof:
        rijen = ""
        for p, x in prof:
            tips = "".join(f"<li>{e(t.strip())}</li>" for t in (x.get("tips") or "").splitlines() if t.strip())
            rijen += (f"<li><b>{e(sp.setnaam(x))}</b>: PTT {e(p.get('ptt_methode', ''))}, TXDELAY "
                      f"{int(p.get('txdelay_ms') or 300)} ms{f'<ul>{tips}</ul>' if tips else ''}</li>")
        uitleg = (f"<details><summary>Sets met een {e(sp.AANSLUITINGEN[aansl])} die bij anderen werken "
                  f"({len(prof)})</summary><ul class='uitleg'>{rijen}</ul></details>")
    via = sp.AANSLUITINGEN.get(aansl, "interface (DigiRig, geluidskaart of PTT-kabel)")
    return (f"<label>Welke set hangt eraan? <small>Noodnet ziet alleen de {e(via)}, niet de set. Kies je set, dan neemt "
            f"Noodnet werkende instellingen van anderen over (als die er zijn) en kun je jouw instellingen delen.</small></label>"
            f"<select name='set_kies'>{opties}</select>"
            f"<label>Of typ de naam <small>als hij er niet bij staat, bijv. 'Baofeng UV-82'</small></label>"
            f"<input type='text' name='set_type' value='{e(getypt)}' maxlength='60'>{uitleg}")


def lees_welke_set(f, r):
    """De gekozen of getypte set in r['set_type'] zetten, en het setprofiel (TXDELAY) overnemen. Geeft het profiel of None."""
    if "set_type" in f or "set_kies" in f:      # zonder deze velden (ander formulier): de bewaarde set houden
        naam = (f.get("set_type") or "").strip() or (f.get("set_kies") or "").strip()
        r["set_type"] = re.sub(r"\s+", " ", naam).strip()[:60]
    r.setdefault("set_type", "")
    aansl = aansluiting(r)
    p = None
    if r["set_type"] and aansl and sp.aan():
        try:
            p = sp.profiel_zonder_cat(r["set_type"], aansl)
        except Exception:
            p = None
    if p:
        try:
            r["txdelay_ms"] = max(50, min(1000, int(p.get("txdelay_ms") or 300)))
        except (TypeError, ValueError):
            pass
    return p


def raad_aan(kaarten, poorten):
    """Eerste voorstel: USB-geluidskaart en (bij Yaesu SCU-17 / Icom) de standaardpoort voor PTT."""
    # Op een pc nooit vanzelf de ingebouwde geluidskaart (microfoon/luidspreker van de laptop) kiezen
    reserve = "" if PC else (kaarten[0][0] if kaarten else "")
    kaart = next((k for k, b in kaarten if "USB" in b or "CODEC" in k.upper()), reserve)
    ptt = ""
    for pad, _ in poorten:
        n = os.path.basename(pad).lower()
        if "ic-9700" in n or "ic9700" in n or "ic-7" in n:   # Icom: poort A, menu USB SEND = USB (A) RTS
            if _poortletter(os.path.basename(pad)) == "A" or not ptt:
                ptt = pad
            continue
        if "cp2105" in n and "if01" in n and not ptt:       # Yaesu SCU-17: tweede poort = PTT
            ptt = pad
    return kaart, ptt


# ---------------------------------------------------------------------------
# Configuratie maken
# ---------------------------------------------------------------------------

def maak_direwolf(roepnaam, r):
    kaart = r.get("geluidskaart") or "CODEC"
    ptt = ""
    if rig.cat_actief(r):
        ptt = "# PTT via CAT: rigctld (dienst noodnet-rigctld)\nPTT RIG 2 localhost:4532"
    elif r.get("ptt_poort") and r.get("ptt_methode") in ("RTS", "DTR"):
        ptt = f"PTT {r['ptt_poort']} {r['ptt_methode']}"
    try:
        txdelay = max(5, min(100, round(int(r.get("txdelay_ms") or 300) / 10)))     # in stappen van 10 ms
    except (TypeError, ValueError):
        txdelay = 30
    tekst = f"""# Gemaakt door de Noodnet-beheerpagina ({time.strftime('%Y-%m-%d %H:%M')}).
# Wijzig via de beheerpagina (tabblad Radio); met de hand wijzigen wordt overschreven.
ADEVICE plughw:CARD={kaart},DEV=0
ACHANNELS 1
CHANNEL 0
MYCALL {roepnaam or 'N0CALL'}
MODEM 1200
{ptt or '# geen PTT ingesteld (VOX van de set)'}
TXDELAY {txdelay}
TXTAIL 10
DWAIT 0
SLOTTIME 10
PERSIST 63
KISSPORT 8001
AGWPORT 0
"""
    reservekopie(DIREWOLF_CONF)
    with open(DIREWOLF_CONF, "w", encoding="utf-8") as f:
        f.write(tekst)


def rnode_waarschuwingen(r, net):
    """Tegenstrijdigheden tussen tabblad Radio (poorten) en tabblad Netwerk (banden aan/uit)."""
    lora = (net or {}).get("lora") or {}
    uit = []
    for band in ("433", "868"):
        poort, aan = r.get(f"rnode_{band}"), band in lora
        if poort and not aan:
            uit.append(f"RNode {band} MHz heeft een poort (tabblad Radio), maar {band} MHz staat uit op tabblad Netwerk: "
                       f"deze RNode wordt niet gebruikt. Vink {band} MHz aan op tabblad Netwerk als je hem wilt gebruiken.")
        if aan and not poort:
            uit.append(f"{band} MHz staat aan op tabblad Netwerk, maar op tabblad Radio is geen RNode-poort voor {band} MHz gekozen. "
                       f"Heeft dit steunpunt geen {band}-RNode? Dan is dit goed: vrijwilligers op {band} MHz kunnen hier dan niet melden.")
    if not any(r.get(f"rnode_{b}") and b in lora for b in ("433", "868")):
        uit.append("Geen enkele RNode is in gebruik: kies op tabblad Radio een poort voor een band die op tabblad Netwerk aan staat.")
    return uit


SUDO = os.environ.get("NOODNET_SUDO", "sudo")


def rnode_bereik(poort, timeout=25):
    """Frequentiebereik (laag, hoog) in MHz van de RNode op deze poort, via 'rnodeconf --info'; None als onbekend.
    De poort moet vrij zijn (rnsd gestopt)."""
    exe = os.path.join(os.path.dirname(sys.executable), "rnodeconf")
    if not os.path.exists(exe):
        exe = "rnodeconf"
    try:
        uit = subprocess.run([exe, poort, "--info"], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"Frequency range\s*:\s*([\d.]+)\s*MHz\s*-\s*([\d.]+)\s*MHz", uit.stdout + uit.stderr)
    return (float(m.group(1)), float(m.group(2))) if m else None


def controleer_rnode_banden(r, oud):
    """Leest uit welke band elke gekozen RNode echt is (alleen als de keuze veranderd is) en geeft fouten
    als een RNode bij de verkeerde band staat. Stopt daarvoor even rnsd en de brug."""
    gekozen = {b: r.get(f"rnode_{b}") for b in ("433", "868") if r.get(f"rnode_{b}")}
    if not gekozen or all(oud.get(f"rnode_{b}") == p for b, p in gekozen.items()):
        return []
    try:
        subprocess.run([SUDO, "-n", SYSTEMCTL, "stop", "noodnet-brug", "rnsd"], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass
    time.sleep(1)
    fouten, bereik = [], {}
    for band, poort in gekozen.items():
        bereik[band] = rnode_bereik(poort)
    for band, poort in gekozen.items():
        b = bereik[band]
        if not b:
            continue                    # niet uit te lezen: niet blokkeren
        mhz = 434.1 if band == "433" else 869.525
        if not b[0] <= mhz <= b[1]:
            andere = "868" if band == "433" else "433"
            fouten.append(f"De poort bij RNode {band} MHz is een RNode voor {b[0]:.0f}–{b[1]:.0f} MHz, dus een "
                          f"{andere}-RNode. Kies deze poort bij RNode {andere} MHz"
                          + (" (de twee zijn verwisseld)." if gekozen.get(andere) else "."))
    return fouten


def maak_reticulum(r, net):
    """Volledige ~/.reticulum/config voor een steunpunt: transport aan, alleen de RNodes."""
    lora = (net or {}).get("lora") or {}
    ifac = ((net or {}).get("ifac_netwerknaam") or "", (net or {}).get("ifac_wachtwoord") or "")
    # Op een pc een eigen Reticulum-instantie, los van bijv. Sideband/NomadNet van de gebruiker zelf
    pc_instantie = ("  instance_name = noodnet\n  shared_instance_port = 37438\n  instance_control_port = 37439\n"
                    if PC else "")
    delen = [f"""# Gemaakt door de Noodnet-beheerpagina ({time.strftime('%Y-%m-%d %H:%M')}).
# Wijzig via de beheerpagina (tabbladen Radio en Netwerk).

[reticulum]
  enable_transport = Yes
  share_instance = Yes
  panic_on_interface_error = No
{pc_instantie}
[logging]
  loglevel = 4

[interfaces]
"""]
    for band, titel in (("433", "RNode 433 MHz"), ("868", "RNode 868 MHz")):
        poort = r.get(f"rnode_{band}")
        l = lora.get(band)
        if not poort or not l:
            continue
        blok = f"""  [[{titel}]]
    type = RNodeInterface
    enabled = Yes
    port = {poort}
    frequency = {l['frequentie']}
    bandwidth = {l['bandbreedte']}
    txpower = {int(r.get(f'txpower_{band}') or l.get('vermogen_dbm') or 10)}
    spreadingfactor = {l['sf']}
    codingrate = {l['cr']}
    airtime_limit_long = 10
    airtime_limit_short = 33
"""
        if any(ifac):
            blok += f"    network_name = {ifac[0]}\n    passphrase = {ifac[1]}\n"
        delen.append(blok + "\n")
    os.makedirs(os.path.dirname(RNS_CONFIG), exist_ok=True)
    reservekopie(RNS_CONFIG)
    with open(RNS_CONFIG, "w", encoding="utf-8") as f:
        f.write("".join(delen))


# ---------------------------------------------------------------------------
# Hotspot en netwerk
# ---------------------------------------------------------------------------

def _uit(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return ""


def hotspot_status():
    h = lees(HOTSPOT_FILE, {}) or {}
    actief = _uit([NMCLI, "-t", "-f", "NAME,TYPE,DEVICE", "con", "show", "--active"])
    aan = _uit([SYSTEMCTL, "is-active", "noodnet-ap"]).strip() == "active"
    clients = 0
    st = _uit(["iw", "dev", "wlan0", "station", "dump"])
    if st:
        clients = st.count("Station ")
    kabel = ""
    for r in actief.splitlines():
        delen = r.split(":")
        if len(delen) >= 3 and delen[1] == "802-3-ethernet":
            kabel = delen[2]
    internet = "dev" in _uit(["ip", "route", "get", "1.1.1.1"])
    return {"aan": aan, "ssid": h.get("ssid", ""), "wachtwoord": h.get("wachtwoord", ""),
            "adres": "10.42.0.1", "clients": clients, "kabel": kabel, "internet": internet}


def html_hotspot():
    if PC:
        return ""
    h = hotspot_status()
    if h["aan"]:
        kop = f"<span class='punt p-ok'></span><b>Hotspot aan</b> &middot; {h['clients']} apparaat/apparaten verbonden"
    else:
        kop = ("<span class='punt p-let'></span><b>Hotspot staat nu uit</b> - de Pi gebruikt een ander netwerk "
               "(bijvoorbeeld je thuis-wifi tijdens installeren of bijwerken). Na een herstart, of zodra dat netwerk "
               "wegvalt, gaat de hotspot binnen een minuut vanzelf aan.")
    net = "via de netwerkkabel" if h["kabel"] and h["internet"] else ("geen" if not h["internet"] else "ja")
    return f"""<section><h2>Wifi-hotspot</h2><p>{kop}</p>
<div class="rij"><div><label>Netwerknaam</label><div class="mono">{e(h['ssid'] or '-')}</div></div>
<div><label>Wachtwoord</label><div class="mono">{e(h['wachtwoord'] or '-')}</div></div></div>
<div class="rij"><div><label>Beheerpagina via de hotspot</label><div class="mono">http://{h['adres']}:8080</div></div>
<div><label>Internet</label><div>{e(net)}</div></div></div>
<p class="uitleg" style="margin-top:10px">Android meldt bij de hotspot "geen internet": kies dan <i>Verbonden blijven</i>.</p></section>"""


# ---------------------------------------------------------------------------
# Testuitzending (PTT + geluid controleren)
# ---------------------------------------------------------------------------

def testuitzending(roepnaam, lang=False, wacht=None):
    """Laat Direwolf een kort testbericht op 2 m uitzenden. Direwolf zet daarvoor
    de PTT aan, dus dit test PTT en geluid in een keer. Geeft (gelukt, [regels])."""
    import socket
    import noodnet_proto as proto
    if not roepnaam or roepnaam.upper().startswith("N0CALL"):
        return False, ["Stel eerst je eigen roepnaam in."]
    if _uit([SYSTEMCTL, "is-active", "direwolf"]).strip() != "active":
        return False, ["Direwolf draait niet. Kies hieronder de geluidskaart en sla op."]
    tekst = f"Noodnet test {roepnaam.upper()} - geen actie nodig"
    frames = [tekst] if not lang else [f"{tekst} ({i}/4) " + "-" * 150 for i in range(1, 5)]
    begin = time.time()
    try:
        with socket.create_connection(("127.0.0.1", 8001), timeout=5) as s:
            for t in frames:
                s.sendall(proto.kiss_encode(proto.ax25_ui(roepnaam, "TEST", t)))
            time.sleep(0.5)
    except (OSError, ValueError) as fout:
        return False, [f"Geen verbinding met Direwolf (poort 8001): {fout}"]
    time.sleep(wacht if wacht is not None else (7 if lang else 3))
    log = _uit([JOURNALCTL, "-u", "direwolf", "--no-pager", "-o", "cat",
                "--since", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(begin - 1))])
    regels = [r.strip() for r in log.splitlines() if ">TEST" in r or "PTT" in r or "rror" in r]
    return True, regels[-8:]


AMIXER = os.environ.get("NOODNET_AMIXER", "amixer")


def mixer(kaart):
    """Regelaars van de geluidskaart: {"zend": (naam, %), "ontvang": (naam, %)} (alleen wat er is)."""
    if not kaart:
        return {}
    tekst = _uit([AMIXER, "-c", kaart, "scontents"])
    regelaars, huidig = [], None
    for regel in tekst.splitlines():
        m = re.match(r"Simple mixer control '(.+)',(\d+)", regel)
        if m:
            huidig = {"naam": m.group(1), "caps": "", "p": None, "c": None}
            regelaars.append(huidig)
        elif huidig is not None:
            if "Capabilities:" in regel:
                huidig["caps"] = regel
            pct = re.search(r"\[(\d+)%\]", regel)
            if pct and ":" in regel:
                soort = "p" if "Playback" in regel else ("c" if "Capture" in regel else None)
                if soort and huidig[soort] is None:
                    huidig[soort] = int(pct.group(1))

    def kies(cap, soort, voorkeur):
        kandidaten = [r for r in regelaars if re.search(rf"\b{cap}\b", r["caps"]) and r[soort] is not None]
        kandidaten.sort(key=lambda r: next((i for i, v in enumerate(voorkeur) if v in r["naam"].lower()), 99))
        return (kandidaten[0]["naam"], kandidaten[0][soort]) if kandidaten else None

    uit = {}
    z = kies("pvolume", "p", ["speaker", "pcm", "headphone", "master"])
    o = kies("cvolume", "c", ["mic", "capture", "line"])
    if z:
        uit["zend"] = z
    if o:
        uit["ontvang"] = o
    return uit


def zet_niveaus(r=None):
    """Zet de opgeslagen niveaus op de geluidskaart (ook bij het starten van Direwolf). Geeft [fouten]."""
    r = r or instellingen()
    kaart = r.get("geluidskaart")
    m = mixer(kaart)
    fouten = []
    for sleutel, extra in (("zend", ["unmute"]), ("ontvang", ["cap"])):
        waarde = r.get(f"niveau_{sleutel}")
        if waarde is None or sleutel not in m:
            continue
        try:
            subprocess.run([AMIXER, "-q", "-c", kaart, "sset", m[sleutel][0], f"{int(waarde)}%"] + extra,
                           check=True, capture_output=True, text=True, timeout=5)
        except Exception as fout:
            fouten.append(f"Niveau {sleutel} zetten lukte niet: {getattr(fout, 'stderr', '') or fout}")
    return fouten


def ontvangen_niveaus(n=6):
    """Laatste 'audio level' van Direwolf (ontvangen packets): [(tijd, niveau)]."""
    log = _uit([JOURNALCTL, "-u", "direwolf", "--no-pager", "-o", "short-iso", "-n", "400"])
    uit = []
    for regel in log.splitlines():
        m = re.search(r"audio level = (\d+)", regel)
        if m:
            tijd = regel.split(" ", 1)[0][11:19] if "T" in regel[:20] else ""
            uit.append((tijd, int(m.group(1))))
    return uit[-n:]


def gehoorde_stations(uren=24, log=None):
    """Stations die Direwolf de laatste uren op 2 m hoorde, uit 'CALL audio level = N(...)'.
    Geeft [{call, laatst (epoch), niveau, niveaus, aantal}], nieuwste eerst."""
    if log is None:
        log = _uit([JOURNALCTL, "-u", "direwolf", "--no-pager", "-o", "short-iso", "--since", f"-{int(uren)}h"])
    st = {}
    for regel in log.splitlines():
        kop, _, bericht = regel.partition(": ")
        m = re.search(r"^(?:\[[^\]]*\]\s*)?([A-Za-z0-9]{1,6}(?:-\d{1,2})?)\s+audio level = (\d+)", bericht.strip())
        if not m:
            continue
        try:
            t = time.mktime(time.strptime(kop.split(" ", 1)[0][:19], "%Y-%m-%dT%H:%M:%S"))
        except ValueError:
            t = 0
        call, niv = m.group(1).upper(), int(m.group(2))
        x = st.setdefault(call, {"call": call, "laatst": 0, "niveau": niv, "niveaus": [], "aantal": 0})
        x["aantal"] += 1
        x["niveaus"] = (x["niveaus"] + [niv])[-5:]
        if t >= x["laatst"]:
            x["laatst"], x["niveau"] = t, niv
    return sorted(st.values(), key=lambda x: -x["laatst"])


def html_gehoord(uren=24):
    lijst = gehoorde_stations(uren)
    if not lijst:
        return ("<p class='uitleg'>De laatste 24 uur nog niemand gehoord. Laat een ander station een Testuitzending doen "
                "(tabblad Radio) op dezelfde frequentie.</p>")
    vandaag = time.strftime("%Y-%m-%d")
    rijen = ""
    for x in lijst:
        t = x["laatst"]
        wanneer = (time.strftime("%H:%M:%S", time.localtime(t)) if time.strftime("%Y-%m-%d", time.localtime(t)) == vandaag
                   else time.strftime("%d-%m %H:%M", time.localtime(t))) if t else "?"
        reeks = " ".join(str(n) for n in x["niveaus"])
        rijen += (f"<tr><td class='mono'><b>{e(x['call'])}</b></td><td class='mono'>{wanneer}</td>"
                  f"<td><b>{x['niveau']}</b><br><small style='color:var(--zacht)'>{e(reeks)}</small></td>"
                  f"<td>{e(advies_kort(x['niveau']))}</td><td>{x['aantal']}</td></tr>")
    return ("<table><tr><th>Station</th><th>Laatst</th><th>Niveau</th><th>Advies</th><th>Aantal</th></tr>" + rijen +
            "</table><p class='uitleg'>Niveau zoals Direwolf het meet; ideaal rond 50 (30-70). Te laag of te hoog bij een "
            "ander station: dat station past zijn <b>zendniveau</b> aan. Bij alle stations te laag of te hoog: pas hier het "
            "<b>ontvangstniveau</b> aan. Kleine regel: de laatste 5 metingen.</p>")


def advies_kort(niveau):
    if niveau < 15:
        return "te zacht"
    if niveau > 100:
        return "te hard"
    return "goed" if 30 <= niveau <= 70 else "bruikbaar"


def advies_niveau(niveau):
    if niveau < 15:
        return "te zacht: ontvangstniveau omhoog (of volume/AF van de set)"
    if niveau > 100:
        return "te hard: ontvangstniveau omlaag"
    if 30 <= niveau <= 70:
        return "goed"
    return "bruikbaar (ideaal is rond 50)"


def html_testuitzending(verborgen, r=None, uitslag=""):
    r = r or instellingen()
    if DELEN_PLEK in uitslag:
        uitslag = uitslag.replace(DELEN_PLEK, html_werkte(verborgen, r))
    m = mixer(r.get("geluidskaart"))
    ptt = "Er is geen PTT-poort gekozen: de set moet dan op VOX staan." if not r.get("ptt_poort") and not rig.cat_actief(r) else ""

    def balk(sleutel, titel, uitleg):
        if sleutel not in m:
            return f"<label>{titel}</label><p class='uitleg'>Deze geluidskaart heeft geen regelaar hiervoor; stel het in op de set.</p>"
        naam, huidig = m[sleutel]
        waarde = r.get(f"niveau_{sleutel}", huidig)
        return (f'<label>{titel} <small>{e(uitleg)} (regelaar {e(naam)})</small></label>'
                f'<div style="display:flex;gap:12px;align-items:center"><input type="range" name="niveau_{sleutel}" min="0" max="100" '
                f'value="{int(waarde)}" style="flex:1" oninput="this.nextElementSibling.textContent=this.value+\'%\'">'
                f'<b style="min-width:3em">{int(waarde)}%</b></div>')

    ontv = html_gehoord()
    return f"""<section id="test"><h2>3 Geluidsniveau en testuitzending</h2>{uitslag}
<form method="post" action="/radiotest">{verborgen}
{balk("zend", "Zendniveau", "Pi naar de set: bepaalt de zwaai")}
{balk("ontvang", "Ontvangstniveau", "set naar de Pi")}
<p class="uitleg" style="margin-top:8px">Met de testknoppen worden eerst de niveaus opgeslagen. De Pi zendt dan een kort
testbericht uit (AX.25, met jouw roepnaam). Kijk of de set op <b>zenden</b> gaat. Luister op een tweede ontvanger: een
schoon, niet vervormd packet-geluid. Vervormd of overstuurd: zendniveau omlaag. Komt het bij de ander niet aan: wat
omhoog. Begin rond 50%. <b>Lang</b> houdt de zender ongeveer 6 seconden aan (vermogen/SWR aflezen).</p>
{f'<div class="melding let">{e(ptt)}</div>' if ptt else ''}
<div class="balk"><button type="submit" name="duur" value="kort">Opslaan + testuitzending (1 s)</button>
<button type="submit" name="duur" value="lang" class="licht">Lang (6 s)</button>
<button type="submit" name="duur" value="opslaan" class="licht">Alleen opslaan</button></div></form>
<h3 style="margin-top:16px">Gehoorde stations op 2 m (laatste 24 uur)</h3>{ontv}
<p class="uitleg">Ververs de pagina na een nieuw ontvangen packet.</p></section>"""


def verwerk_test(roepnaam, f):
    """Formulier van 'Geluidsniveau en testuitzending': niveaus opslaan, dan eventueel testen. Geeft html."""
    r = instellingen()
    fouten = []
    for sleutel in ("zend", "ontvang"):
        if f.get(f"niveau_{sleutel}") not in (None, ""):
            try:
                r[f"niveau_{sleutel}"] = max(0, min(100, int(f[f"niveau_{sleutel}"])))
            except ValueError:
                pass
    schrijf(RADIO_FILE, r)
    fouten += zet_niveaus(r)
    uit = "".join(f'<div class="melding fout">{e(x)}</div>' for x in fouten)
    if f.get("duur") in ("kort", "lang"):
        gelukt, regels = testuitzending(roepnaam, lang=f.get("duur") == "lang")
        uit += html_testuitslag(gelukt, regels)
        if gelukt:
            uit += DELEN_PLEK          # html_testuitzending zet hier stap 4 'Werkte het?' (met delen)
    elif not fouten:
        uit += '<div class="melding ok">Niveaus opgeslagen en ingesteld.</div>'
    return uit


def html_testuitslag(gelukt, regels):
    if not gelukt:
        return "".join(f'<div class="melding fout">{e(r)}</div>' for r in regels)
    uit = ('<div class="melding ok">Testbericht naar Direwolf gestuurd. Ging de set op zenden? '
           'Zo niet: controleer de PTT-poort en PTT-methode hieronder.</div>')
    if regels:
        uit += '<section><h2>Direwolf meldt</h2><pre class="mono" style="white-space:pre-wrap">' + \
               e("\n".join(regels)) + "</pre></section>"
    return uit


# ---------------------------------------------------------------------------
# Tabblad Radio
# ---------------------------------------------------------------------------

def html_set(rol, verborgen, r):
    """Live gegevens van de set (CAT) of een duidelijke opdracht zonder CAT."""
    doel = rig.doelfrequentie()
    waar = "tabblad Netwerk" if rol == "steunpunt" else "tabblad Instellingen"
    if not rig.cat_actief(r):
        aansl = aansluiting(r)
        welke = ""
        if r.get("set_type") and aansl:
            tips = "".join(f"<li>{e(t.strip())}</li>" for t in sp.tips_voor_naam(r["set_type"]).splitlines() if t.strip())
            welke = (f"<p class='uitleg'>Set: <b>{e(r['set_type'])}</b> via {e(sp.AANSLUITINGEN.get(aansl, aansl))}"
                     f"{', TXDELAY ' + str(int(r.get('txdelay_ms') or 300)) + ' ms' if r.get('txdelay_ms') else ''}.</p>"
                     + (f"<details><summary>Instellingen op de set</summary><ul class='uitleg'>{tips}</ul></details>" if tips else ""))
        return (f"<section><h2>Frequentie</h2><div class='melding let' style='font-size:18px'>Zet je set op "
                f"<b>{rig.mhz(doel)}</b>, FM (datamode als je set dat heeft).</div>{welke}<p class='uitleg'>De frequentie van de "
                f"gemeente staat op het {waar}. Met CAT (hieronder) zet de Pi de set zelf goed.</p></section>")
    st = rig.status()
    if "fout" in st:
        live = f"<div class='melding fout'>Geen verbinding met de set via CAT: {e(st['fout'])}. Staat de set aan en klopt de CAT-poort?</div>"
    else:
        freq_goed = abs(st["frequentie"] - doel) <= 100
        mode = (st.get("mode") or "?").upper()
        mode_goed = rig.mode_goed(r, mode)
        verwacht = "FM" if r.get("cat_mode") == "FM" else "datamode (PKTFM)"
        live = (f"<table><tr><td>Frequentie</td><td><b>{rig.mhz(st['frequentie'])}</b> "
                f"{'✓' if freq_goed else '<span style=color:var(--rood)>≠ gemeente ' + rig.mhz(doel) + '</span>'}</td></tr>"
                f"<tr><td>Mode</td><td>{e(st.get('mode') or '?')} "
                f"{'✓' if mode_goed else '<span style=color:var(--rood)>verwacht: ' + verwacht + '</span>'}</td></tr>"
                f"<tr><td>S-meter</td><td>{rig.s_meter(st.get('s'))}</td></tr>"
                f"<tr><td>Vermogen</td><td>{rig.watt_tekst(st)}</td></tr>"
                f"<tr><td>Zenden</td><td>{'ja' if st.get('ptt') else 'nee'}</td></tr></table>")
    log = "".join(f"<tr><td class='mono'>{e(t)}</td><td>{e(x)}</td></tr>" for t, x in rig.logregels())
    return f"""<section><h2>Set (CAT)</h2><p class="uitleg">{e(rig.MODEL_NAAM.get(int(r.get('cat_model') or 0), 'model ' + str(r.get('cat_model'))))}
· frequentie van de gemeente: <b>{rig.mhz(doel)}</b> ({waar}). Draait iemand aan de set, dan zet de Pi hem terug.</p>{live}
<form method="post" action="/set_nu" class="balk">{verborgen}<button type="submit">Set nu instellen</button></form>
{('<details style="margin-top:10px"><summary>Laatste acties</summary><table>' + log + '</table></details>') if log else ''}</section>"""


STAPPEN = [("zoek", "Zoek mijn set"), ("gebruik", "Gebruiken"), ("test", "Testuitzending"), ("werkte", "Werkte het?")]


def html_stappen(rol, stap=""):
    """De stappen bovenaan het tabblad Radio (zoals het tabblad Set in AX25Chat); de stap waar je bent licht op."""
    doel = {"zoek": "#zoek", "gebruik": "#zoek", "test": "#test", "werkte": "#test"}
    nr = [k for k, _ in STAPPEN].index(stap) if stap in doel else -1
    uit = "".join(f'<a href="{doel[k]}" class="stap {"nu" if i == nr else ("klaar" if i < nr else "")}"><b>{i + 1}</b> {e(naam)}</a>'
                  for i, (k, naam) in enumerate(STAPPEN))
    extra = " Kies daarna onderaan de <a href='#rnodes'>RNodes</a>." if rol == "steunpunt" else ""
    return (f'<section id="stappen"><h2>Set instellen in 4 stappen</h2><div class="stapbalk">{uit}</div>'
            f'<p class="uitleg">Zoek de set, tik bij het voorstel op <b>Gebruiken</b> en doe een testuitzending. Daarna vraagt '
            f'Noodnet of het werkte (en of je het anoniem wilt delen).{extra} '
            f'Lukt zoeken niet, gebruik dan <a href="#handmatig">Handmatig instellen</a>.</p></section>')


def html_setprofielen(verborgen):
    """Uitklapblok onder Zoek mijn set: setprofielen aan/uit en de lijst nu bijwerken."""
    laatste = sp.LAATSTE.get("tekst") or ""
    return f"""<details id="setprofielen"><summary>Setprofielen (gedeelde instellingen per set)</summary>
<form method="post" action="/setprofielen">{verborgen}<p class="uitleg">Werkende instellingen per set, gedeeld door gebruikers
van Noodnet en AX25Chat (lijst op ied.nl). Zoek mijn set probeert die eerst en laat de menu-instellingen van de set zien.
Er zit een lijst bij deze versie, dus het werkt ook zonder internet. Heeft {'deze computer' if PC else 'de Pi'} internet,
dan haalt Zoek mijn set de nieuwste lijst op. Daarbij gaat alleen een willekeurig installatienummer mee (voor een
anonieme telling), geen roepnaam en niets over de set.</p>
<p class="mono">Lijst: {e(sp.omschrijving())}</p>{f"<p class='uitleg'>{e(laatste)}</p>" if laatste else ""}
<label><input type="checkbox" name="aan" value="1"{" checked" if sp.aan() else ""} style="width:auto"> Setprofielen gebruiken</label>
<label><input type="checkbox" name="delen" value="1"{" checked" if sp.delen() else ""} style="width:auto"> Vragen of ik werkende
instellingen wil delen <small>(anoniem; er gaat pas iets weg als je op Ja of Nee tikt)</small></label>
<div class="balk"><button type="submit" name="actie" value="opslaan" class="licht">Opslaan</button>
<button type="submit" name="actie" value="bijwerken" class="licht">Lijst nu bijwerken</button></div></form></details>"""


def verwerk_setprofielen(f):
    """Formulier Setprofielen. Geeft (gelukt, tekst)."""
    if f.get("actie") == "bijwerken":
        return sp.bijwerken(timeout=10)
    sp.zet_aan(f.get("aan") == "1", f.get("delen") == "1")
    return True, (("Setprofielen staan aan." if sp.aan() else
                   "Setprofielen staan uit: Zoek mijn set gebruikt alleen wat Noodnet zelf kent.")
                  + (" Noodnet vraagt of je werkende instellingen wilt delen (alleen na jouw klik)." if sp.delen()
                     else " Noodnet vraagt niet meer om te delen."))


DELEN_PLEK = "<!--setprofielen-delen-->"
DEELVRAAG_TONEN = 60          # na het delen blijft het blok nog even staan (met 'Al gedeeld op …')
WERKTE_NIET = [
    "Ging de set <b>niet op zenden</b>? Kijk bij <a href='#handmatig'>Handmatig instellen</a> naar de besturing. "
    "Met CAT: zie bovenaan of de set antwoordt, en bij een Icom <i>USB SEND</i> op OFF. Zonder CAT: klopt de PTT-poort, of staat VOX aan?",
    "Ging hij wel op zenden, maar klinkt het vervormd of hoor je bijna niets? Zet het <b>zendniveau</b> lager of hoger "
    "en probeer opnieuw. Met <b>Lang (6 s)</b> kun je het vermogen en de SWR aflezen.",
]


def melding_nu(r=None):
    """De melding voor de setprofielen met de huidige instellingen. Geeft (melding of None, reden)."""
    r = r or instellingen()
    aansl = aansluiting(r)
    poort = r.get("cat_poort") if rig.cat_actief(r) else (r.get("ptt_poort") if aansl == "digirig" else "")
    return sp.melding(r, sp.usb_kenmerk(poort or ""), rig.hamlib_versie(), aansl)


def html_delen(verborgen, r, plek="test"):
    """De instellingen anoniem delen (alleen als delen aan staat en de set CAT heeft)."""
    m, _ = melding_nu(r)
    if not m:
        return ""
    if not sp.delen():
        return ("<p class='uitleg'>Werkte het? Dan kun je anderen met dezelfde set helpen door deze instellingen anoniem te "
                "delen. Je hebt dat vragen uitgezet (Zoek mijn set → <a href='#setprofielen'>Setprofielen</a>).</p>")
    eerder = sp.gedeeld(m)
    al = (f"<p class='uitleg'>Al gedeeld op {time.strftime('%d-%m-%Y', time.localtime(eerder.get('tijd') or 0))} "
          f"als '{e(eerder.get('uitkomst', ''))}'. Nog eens delen vervangt die melding.</p>") if eerder else ""
    toon = json.dumps(m, ensure_ascii=False, indent=1)
    welke = ""
    if m["profiel"].get("aansluiting"):
        welke = f"<div style='margin-bottom:8px'>{html_welke_set(m['profiel']['aansluiting'], r.get('set_type'), bekend=False)}</div>"
        if not m.get("set_naam"):
            toon += "\n(set_naam: de set die je hierboven kiest of intypt)"
    return f"""<form method="post" action="/setprofiel_delen" style="margin:10px 0 0">{verborgen}{welke}
<input type="hidden" name="plek" value="{e(plek)}">
<p class="uitleg">Deel je antwoord met de setprofielen op ied.nl (dezelfde lijst als AX25Chat), zodat Zoek mijn set deze set
bij anderen meteen goed instelt. <b>Anoniem:</b> geen roepnaam, geen computernaam, geen serienummer. Er gaat alleen mee wat je
onder <i>Wat er verstuurd wordt</i> ziet, en pas als je op een knop tikt. Daarvoor is internet nodig.</p>{al}
<details><summary>Wat er verstuurd wordt</summary><pre class="mono" style="white-space:pre-wrap">{e(toon)}</pre></details>
<div class="balk"><button type="submit" name="uitkomst" value="werkt">Ja, het werkt: anoniem delen</button>
<button type="submit" name="uitkomst" value="mislukt" class="licht">Nee, het werkt niet: anoniem delen</button></div></form>"""


def html_werkte(verborgen, r):
    """Stap 4 na een testuitzending: 'Werkte het?', met tips als het niet werkte en (met toestemming) delen."""
    tips = "".join(f"<li>{x}</li>" for x in WERKTE_NIET)
    return (f'<div id="werkte" class="voorstel"><h3>4 Werkte het?</h3><p class="uitleg">Ging de set op <b>zenden</b> '
            f'(zendlampje) en hoorde je op een tweede ontvanger schoon packet-geluid? Dan is de set klaar.</p>'
            f'{html_delen(verborgen, r)}<details><summary>Werkte het niet?</summary><ul class="uitleg">{tips}</ul></details></div>')


def html_deelvraag(verborgen, r):
    """Blok onder de huidige set: 'Werkt je set? Deel het anoniem'. Ook zonder testuitzending; weg als het gedeeld is."""
    if not sp.delen():
        return ""
    try:
        m, _ = melding_nu(r)
    except Exception:
        return ""
    eerder = sp.gedeeld(m) if m else None
    if not m or eerder and time.time() - (eerder.get("tijd") or 0) > DEELVRAAG_TONEN:
        return ""
    return (f"<section id='deelvraag'><h2>Werkt je set? Help anderen: deel het anoniem</h2>"
            f"<p class='uitleg'>Ging de testuitzending goed, of komen berichten over 2 m aan? Deel dan deze instellingen. "
            f"Wie dezelfde set heeft, krijgt ze bij Zoek mijn set meteen goed. Werkt het niet, dan helpt <i>Nee</i> ook.</p>"
            f"{html_delen(verborgen, r, plek='deelvraag')}"
            f"<p class='uitleg' style='margin-bottom:0'><small>Liever niet? Zet onder <a href='#setprofielen'>Setprofielen</a> "
            f"het vinkje <i>Vragen of ik werkende instellingen wil delen</i> uit.</small></p></section>")


def verwerk_delen(f):
    """Knop Ja/Nee bij het delen. Geeft (gelukt, tekst)."""
    r = instellingen()
    if aansluiting(r):                      # set zonder CAT: welke set het is, onthouden voor de volgende keer
        lees_welke_set(f, r)
        if not r["set_type"]:
            return False, "Kies eerst welke set er aan de DigiRig, geluidskaart of PTT-kabel hangt (of typ de naam)."
        schrijf(RADIO_FILE, r)
    m, reden = melding_nu(r)
    if not m:
        return False, reden
    return sp.stuur(m, f.get("uitkomst", ""))


def html_zoek(verborgen, zoekuitslag=""):
    return f"""<section id="zoek"><h2>1 Zoek mijn set</h2><form method="post" action="/set_zoek" style="margin:0">{verborgen}
<p class="uitleg">{'Deze computer' if PC else 'De Pi'} probeert de bekende sets op de USB-poorten (niet de RNodes, en niet de
PTT-poort van een SCU-17), eerst met de instellingen uit de setprofielen. Een DigiRig (set zonder CAT, bijv. Baofeng
of GM340) wordt herkend; dan kies je welke set eraan hangt. Zet de set aan. Dit duurt tot anderhalve minuut;
Direwolf is zolang even uit.</p>
<div class="melding let">Zet vóór het zoeken <b>PTT via RTS/DTR in de set uit</b> (IC-9700: <i>USB SEND</i> = OFF), en zorg dat er een
goede antenne of dummyload op de set zit. Anders kan de set kort gaan zenden als een poort wordt geopend. Welke
menu-instellingen jouw set nodig heeft, zie je na het zoeken bij het voorstel.</div>
<button type="submit">Zoek mijn set</button></form>{f'<div style="margin-top:14px">{zoekuitslag}</div>' if zoekuitslag else ''}
{html_setprofielen(verborgen)}</section>"""


def html_radio(rol, verborgen, r=None, fouten=(), zoekuitslag="", stap="", test=""):
    """Tabblad Radio, opgebouwd als het tabblad Set van AX25Chat: stappen, huidige set, 1 Zoek mijn set (met de
    voorstellen en setprofielen), 2 Gebruiken (in het voorstel), 3 Testuitzending; daaronder de RNodes (steunpunt)
    en Handmatig instellen (ingeklapt)."""
    r = r or instellingen()
    kaarten = geluidskaarten()
    poorten = seriele_poorten()
    voorstel_kaart, voorstel_ptt = raad_aan(kaarten, poorten)
    kaart = r.get("geluidskaart") or voorstel_kaart
    ptt = r.get("ptt_poort") if r.get("ptt_poort") is not None and r.get("_opgeslagen") else (r.get("ptt_poort") or voorstel_ptt)

    def opties(lijst, gekozen, leeg=None):
        uit = f'<option value="">{e(leeg)}</option>' if leeg else ""
        for waarde, tekst in lijst:
            uit += f'<option value="{e(str(waarde))}" {"selected" if str(waarde) == str(gekozen) else ""}>{e(tekst)}</option>'
        if gekozen and str(gekozen) not in [str(w) for w, _ in lijst]:
            uit += f'<option value="{e(str(gekozen))}" selected>{e(str(gekozen))} (niet gevonden!)</option>'
        return uit

    kaart_opties = opties([(k, f"{k} - {b}") for k, b in kaarten], kaart, "- kies -")
    poort_opties = opties(poorten, ptt, "Geen PTT-poort (VOX)")
    methode = r.get("ptt_methode") or "RTS"
    methode_opties = opties([("CAT", "CAT – de Pi bestuurt de set (aanbevolen)"),
                             ("RTS", "RTS – alleen PTT (Digirig, SCU-17)"), ("DTR", "DTR – alleen PTT")], methode)
    modellen = sorted(rig.MODEL_NAAM.items(), key=lambda x: x[1].lower())
    model_opties = opties(modellen, r.get("cat_model") or "", "- kies je set -")
    cat_poort_opties = opties(poorten, r.get("cat_poort") or "", "- kies -")
    baud_opties = opties([(b, f"{b} baud") for b in rig.SNELHEDEN], r.get("cat_baud") or "", "standaard van het model")
    hs_opties = opties([("", "Standaard van het model"), ("geen", "Geen handshake, RTS aan")], r.get("cat_handshake") or "")
    verm = "" if r.get("cat_watt") in (None, "") else f"{float(r['cat_watt']):g}"
    fout_html = "".join(f'<div class="melding fout">{e(f)}</div>' for f in fouten)
    rnode = ""
    if rol == "steunpunt":
        rnode = f"""<section id="rnodes"><h2>RNodes (LoRa)</h2><p class="uitleg">Kies voor elke RNode de USB-poort. Frequentie, SF, BW, CR en IFAC
komen van het tabblad Netwerk; hier alleen de poort en het zendvermogen van de Pi zelf.</p>
<label>RNode 433 MHz</label><select name="rnode_433">{opties(poorten, r.get('rnode_433', ''), 'Niet aangesloten')}</select>
<label>Zendvermogen 433 <small>dBm; max 10 mW e.r.p.</small></label><input type="number" name="txpower_433" value="{e(str(r.get('txpower_433', 10)))}" min="0" max="10">
<label>RNode 868 MHz</label><select name="rnode_868">{opties(poorten, r.get('rnode_868', ''), 'Niet aangesloten')}</select>
<label>Zendvermogen 868 <small>dBm; max 500 mW e.r.p. op 869,525 MHz</small></label><input type="number" name="txpower_868" value="{e(str(r.get('txpower_868', 14)))}" min="0" max="27">
<p class="uitleg" style="margin-top:8px">Weet je niet welke poort welke RNode is? Trek er één uit, ververs de pagina en kijk welke verdwijnt.</p>
<div class="balk"><button type="submit">Opslaan en herstarten</button></div></section>"""
    geen = "" if poorten else "<div class='melding let vast'>Geen USB-seriële apparaten gevonden. Zijn de set en de RNodes aangesloten en aan?</div>"
    handmatig = f"""<details id="handmatig"{' open' if fouten else ''}><summary>Handmatig instellen</summary>
<section style="margin-top:10px"><p class="uitleg">Meestal niet nodig: Zoek mijn set vult dit in. Ook voor een set zonder CAT
(Digirig, Baofeng, GM340: RTS). De roepnaam komt van het tabblad {'Steunpunt' if rol == 'steunpunt' else 'Instellingen'}.
Na opslaan worden Direwolf (en bij CAT rigctld) opnieuw gestart.</p>
<label>Geluidskaart van de set</label><select name="geluidskaart">{kaart_opties}</select>
<label>Besturing van de set</label><select name="ptt_methode" id="ptt_methode" onchange="toonCat()">{methode_opties}</select>
<div id="cat_deel">
<label>Set <small>staat je set er niet bij? Kies RTS/DTR hierboven</small></label><select name="cat_model">{model_opties}</select>
<div class="rij"><div><label>CAT-poort</label><select name="cat_poort">{cat_poort_opties}</select></div>
<div><label>Snelheid</label><select name="cat_baud">{baud_opties}</select></div></div>
<label>Handshake <small>alleen veranderen als de set (bijv. Yaesu FT-991A) niet antwoordt</small></label>
<select name="cat_handshake">{hs_opties}</select>
<label>Zendvermogen <small>in watt; leeg = niet aanpassen. Blijf binnen je vergunning (bijv. N-licentie 25 W).</small></label>
<input type="text" name="cat_watt" value="{e(verm)}" inputmode="decimal" placeholder="leeg = zoals de set staat">
<p class="uitleg" style="margin-top:8px">De Pi zet de set op de frequentie van de gemeente in de <b>datamode</b> (FM-D/PKT): dan komt het
geluid van USB. PTT gaat via CAT. Icom: CI-V-adres op standaard laten.</p></div>
<div id="rts_deel"><label>PTT-poort</label><select name="ptt_poort">{poort_opties}</select>
{html_welke_set(aansluiting(r) or "digirig", r.get("set_type"))}
<p class="uitleg" style="margin-top:8px">FT-818 met SCU-17: poort B met RTS. Digirig: de CP2102N-poort met RTS. IC-9700: in de set <i>MENU &gt; SET &gt; Connectors &gt; USB SEND</i> op
<b>USB (A) RTS</b> zetten en hier poort A met RTS kiezen.</p></div>
<div class="balk"><button type="submit">Opslaan en herstarten</button></div></section></details>"""
    return (f"""{fout_html}{geen}{html_stappen(rol, stap)}{html_set(rol, verborgen, r)}{"" if DELEN_PLEK in (test or "") else html_deelvraag(verborgen, r)}{html_zoek(verborgen, zoekuitslag)}
{html_testuitzending(verborgen, r, test)}
<form method="post" action="/radio">{verborgen}{rnode}{handmatig}</form>
<script>function toonCat(){{var c=document.getElementById('ptt_methode').value==='CAT';
document.getElementById('cat_deel').style.display=c?'':'none';document.getElementById('rts_deel').style.display=c?'none':'';}}toonCat();</script>""")


VOORSTEL = ("cat_model", "cat_poort", "cat_baud", "cat_handshake", "cat_mode", "geluidskaart")


def verwerk_zoek(rol, roepnaam, herstart, verborgen):
    """Zoek mijn set: lijst bijwerken (als er internet is), CAT-poorten vrijmaken, zoeken, voorstellen tonen (nog niet
    opslaan). Geeft html."""
    r = instellingen()
    bezet = {r.get("rnode_433"), r.get("rnode_868")} - {""}
    if sp.aan():
        sp.bijwerken(timeout=4)          # geen internet: binnen een paar seconden door met de bewaarde lijst
    spm, data = rig._setprofielen()
    dr = digirigs(bezet)                     # set zonder CAT: geen CAT proberen op de DigiRig
    poorten = [(p, l) for p, l in seriele_poorten() if p not in bezet and p not in dict(dr) and rig.zoek_rondes(p, spm, data)]
    if not poorten and not dr:
        return "<div class='melding fout'>Geen USB-poorten gevonden om te proberen (de RNodes worden overgeslagen).</div>"
    # poorten vrijmaken: rigctld laten wachten en Direwolf zonder PTT starten
    tijdelijk = dict(r, ptt_methode="RTS", ptt_poort="")
    if os.path.exists(rig.ENV_FILE):
        os.replace(rig.ENV_FILE, rig.ENV_FILE + ".zoek")
    maak_direwolf(roepnaam, tijdelijk)
    herstart("noodnet-rigctld")
    herstart("direwolf")
    time.sleep(2)
    try:
        gevonden, meld = rig.zoek(poorten) if poorten else ([], [])
    finally:
        if os.path.exists(rig.ENV_FILE + ".zoek"):
            os.replace(rig.ENV_FILE + ".zoek", rig.ENV_FILE)
        maak_direwolf(roepnaam, r)
        herstart("noodnet-rigctld")
        herstart("direwolf")
    if not gevonden and not dr:
        return ("<div class='melding fout'>Geen bekende set gevonden. Staat de set aan en is de USB-kabel aangesloten? "
                "Bij een Icom: staat <i>CI-V USB Port</i> op 'Unlink from [REMOTE]' en CI-V-adres op standaard? "
                "Een set zonder CAT (Digirig, Baofeng, GM340)? Gebruik dan <a href='#handmatig'>Handmatig instellen</a> met RTS.</div>"
                + "".join(f"<div class='melding let'>{e(m)}</div>" for m in meld))
    kaart = r.get("geluidskaart") or raad_aan(geluidskaarten(), seriele_poorten())[0]
    labels = dict(seriele_poorten())
    blokken = ""
    for pad, model, baud, hz, handshake, uit_profiel in gevonden:
        profiel, s = (None, None)
        if spm:
            try:
                profiel, s = spm.beste(spm.usb_kenmerk(pad), model, baud, handshake, rig.hamlib_versie(), data)
            except Exception:
                profiel, s = None, None
        cat_mode = "FM" if profiel and profiel.get("cat_mode") == "FM" else ""
        v = {"cat_model": model, "cat_poort": pad, "cat_baud": baud, "cat_handshake": handshake, "cat_mode": cat_mode,
             "geluidskaart": kaart}
        velden = "".join(f"<input type='hidden' name='{k}' value='{e(str(v[k]))}'>" for k in VOORSTEL)
        uitleg = f"Gevonden op {labels.get(pad, os.path.basename(pad))}, {baud} baud, de set staat op {rig.mhz(hz)}."
        if uit_profiel or profiel:
            uitleg += (f" Instellingen uit een setprofiel ({e((profiel or {}).get('status', 'gedeeld'))}): "
                       "deze combinatie werkt ook bij anderen.")
        tips_tekst = (s or {}).get("tips") or (spm.tips_voor_model(model, data) if spm else "")
        tips = "".join(f"<li>{e(x.strip())}</li>" for x in tips_tekst.splitlines() if x.strip())
        if tips:
            tips = f"<p class='uitleg' style='margin-bottom:0'><b>Instellingen op de set</b></p><ul class='uitleg'>{tips}</ul>"
        details = [f"geluidskaart {kaart or '? (kies hem onder Handmatig instellen)'}", f"CAT {baud} baud"]
        if handshake == "geen":
            details.append("zonder handshake")
        details.append("FM" if cat_mode == "FM" else "datamode")
        blokken += (f"<div class='voorstel'><h3>{e(rig.MODEL_NAAM.get(model, str(model)))}</h3><p class='uitleg'>{uitleg}</p>{tips}"
                    f"<p class='mono'>{e(' · '.join(details))}</p>"
                    f"<form method='post' action='/set_kies' style='margin:0'>{verborgen}{velden}"
                    f"<div class='balk'><button type='submit'>2 Gebruiken</button></div></form></div>")
    for pad, dkaart in dr:
        velden = "".join(f"<input type='hidden' name='{k}' value='{e(str(v))}'>" for k, v in
                         (("ptt_methode", "RTS"), ("ptt_poort", pad), ("geluidskaart", dkaart), ("aansluiting", "digirig")))
        blokken += (f"<div class='voorstel'><h3>DigiRig (set zonder CAT)</h3><p class='uitleg'>Gevonden op "
                    f"{e(labels.get(pad, os.path.basename(pad)))} met geluidskaart {e(dkaart)}. PTT via RTS; zet de set zelf op "
                    f"<b>{rig.mhz(rig.doelfrequentie())}</b> FM. Zet VOX en de roger-piep op de set uit.</p>"
                    f"<form method='post' action='/set_kies' style='margin:0'>{verborgen}{velden}"
                    f"{html_welke_set('digirig', r.get('set_type') if aansluiting(r) == 'digirig' else '')}"
                    f"<div class='balk'><button type='submit'>2 Gebruiken</button></div></form></div>")
    kop = ("Gevonden. Tik op <b>Gebruiken</b>: CAT wordt ingesteld en de set gaat naar de frequentie van de gemeente."
           if gevonden else "Een DigiRig gevonden. Kies welke set eraan hangt en tik op <b>Gebruiken</b>.")
    return (f"<div class='melding ok'>{kop}</div>" + "".join(f"<div class='melding let'>{e(m)}</div>" for m in meld) + blokken)


def kies_set(rol, f, roepnaam, net=None):
    """Knop 'Gebruiken' na Zoek mijn set: CAT met dit model/poort/snelheid opslaan. Geeft (fouten, herstart)."""
    r = instellingen()
    if f.get("ptt_methode") == "RTS":            # DigiRig (set zonder CAT)
        poort, kaart = f.get("ptt_poort", ""), f.get("geluidskaart", "")
        if poort not in [p for p, _ in seriele_poorten()] or kaart not in [k for k, _ in geluidskaarten()]:
            return ["Deze DigiRig is niet (meer) gevonden; zoek opnieuw."], []
        if poort in (r.get("rnode_433"), r.get("rnode_868")):
            return ["Deze poort is een RNode."], []
        r.update({"ptt_methode": "RTS", "ptt_poort": poort, "geluidskaart": kaart, "aansluiting": "digirig",
                  "_opgeslagen": True})
        lees_welke_set(f, r)
        schrijf(RADIO_FILE, r)
        rig.schrijf_env(r)
        maak_direwolf(roepnaam, r)
        return [], ["noodnet-rigctld", "direwolf"]
    try:
        model, baud = int(f.get("cat_model") or 0), int(f.get("cat_baud") or 0)
    except ValueError:
        return ["Ongeldige keuze."], []
    poort = f.get("cat_poort", "")
    if not model or poort not in [p for p, _ in seriele_poorten()]:
        return ["Deze set/poort is niet (meer) gevonden; zoek opnieuw."], []
    if poort in (r.get("rnode_433"), r.get("rnode_868")):
        return ["Deze poort is een RNode."], []
    r.update({"ptt_methode": "CAT", "cat_model": model, "cat_poort": poort, "cat_baud": baud, "ptt_poort": "",
              "aansluiting": "", "set_type": "",
              "cat_handshake": "geen" if f.get("cat_handshake") == "geen" else "",
              "cat_mode": "FM" if f.get("cat_mode") == "FM" else "", "_opgeslagen": True})
    if not r.get("geluidskaart") and f.get("geluidskaart") in [k for k, _ in geluidskaarten()]:
        r["geluidskaart"] = f["geluidskaart"]
    schrijf(RADIO_FILE, r)
    rig.schrijf_env(r)
    maak_direwolf(roepnaam, r)
    return [], ["noodnet-rigctld", "direwolf"]


def html_set_kort(r=None):
    """Eén regel voor het tabblad Status."""
    r = r or instellingen()
    doel = rig.doelfrequentie()
    if not rig.cat_actief(r):
        return f"<tr><td>2 m-frequentie</td><td>Zet de set op <b>{rig.mhz(doel)}</b> FM (geen CAT)</td></tr>"
    st = rig.status()
    if "fout" in st:
        return "<tr><td>Set (CAT)</td><td style='color:var(--rood)'>geen verbinding – tabblad Radio</td></tr>"
    goed = abs(st["frequentie"] - doel) <= 100
    return (f"<tr><td>Set (CAT)</td><td><b>{rig.mhz(st['frequentie'])}</b> {e(st.get('mode') or '')} "
            f"{'✓' if goed else '<span style=color:var(--rood)>wordt teruggezet naar ' + rig.mhz(doel) + '</span>'}</td></tr>")


def verwerk_radio(rol, f, roepnaam, net=None):
    """Slaat op en maakt de configuraties. Geeft (fouten, [diensten om te herstarten])."""
    r = instellingen()
    fouten = []
    r["geluidskaart"] = f.get("geluidskaart", "").strip()
    r["ptt_poort"] = f.get("ptt_poort", "").strip()
    r["ptt_methode"] = f.get("ptt_methode", "RTS") if f.get("ptt_methode") in ("CAT", "RTS", "DTR") else "RTS"
    r["_opgeslagen"] = True
    if not r["geluidskaart"]:
        fouten.append("Kies de geluidskaart van de set.")
    if r["ptt_methode"] == "CAT":
        try:
            r["cat_model"] = int(f.get("cat_model") or 0)
            r["cat_baud"] = int(f.get("cat_baud") or 0)
            v = (f.get("cat_watt") or "").strip().replace(",", ".").lower().replace("w", "").strip()
            r["cat_watt"] = float(v) if v else None
        except ValueError:
            fouten.append("CAT: kies een set, en vul het vermogen in als getal (watt).")
        r["cat_poort"] = f.get("cat_poort", "").strip()
        if not r.get("cat_model") or not r["cat_poort"]:
            fouten.append("CAT: kies je set en de CAT-poort (of gebruik Zoek mijn set).")
        if r.get("cat_watt") is not None and not 0.1 <= r["cat_watt"] <= 200:
            fouten.append("CAT: vul het zendvermogen in watt in (bijv. 25), of laat het leeg.")
        if not r.get("cat_baud"):
            r["cat_baud"] = next((b[0] for m, _, _, b in rig.MODELLEN if m == r.get("cat_model")), 19200)
        r["cat_handshake"] = "geen" if f.get("cat_handshake") == "geen" else ""
        r["ptt_poort"] = ""
        r["aansluiting"], r["set_type"] = "", ""
    else:
        r["aansluiting"] = ""                 # opnieuw bepalen (DigiRig of PTT-kabel)
        r["aansluiting"] = aansluiting(r)
        lees_welke_set(f, r)
    herstart = ["noodnet-rigctld", "direwolf"]
    rnode_fouten = []
    if rol == "steunpunt":
        r["rnode_433"] = f.get("rnode_433", "").strip()
        r["rnode_868"] = f.get("rnode_868", "").strip()
        try:
            r["txpower_433"] = int(f.get("txpower_433") or 10)
            r["txpower_868"] = int(f.get("txpower_868") or 14)
        except ValueError:
            rnode_fouten.append("Zendvermogen moet een heel getal zijn.")
        if r["txpower_433"] > 10:
            rnode_fouten.append("433 MHz: maximaal 10 dBm (10 mW e.r.p.).")
        if r["txpower_868"] > 27:
            rnode_fouten.append("868 MHz: maximaal 27 dBm (500 mW e.r.p.).")
        gebruikt = [p for p in (r["rnode_433"], r["rnode_868"], r["ptt_poort"],
                                r["cat_poort"] if r["ptt_methode"] == "CAT" else "") if p]
        if len(gebruikt) != len(set(gebruikt)):
            rnode_fouten.append("Dezelfde poort is twee keer gekozen.")
        if not (r["rnode_433"] or r["rnode_868"]):
            rnode_fouten.append("Kies minstens één RNode-poort.")
        if not rnode_fouten:
            rnode_fouten += controleer_rnode_banden(r, instellingen())
            if rnode_fouten:                  # rnsd en brug weer starten met de oude instellingen
                return rnode_fouten + fouten, ["rnsd", "noodnet-brug"], r
        herstart = ["noodnet-rigctld", "direwolf", "rnsd", "noodnet-brug"]
    if fouten and rol == "steunpunt" and not rnode_fouten:
        # De set is nog niet compleet (bijv. geen geluidskaart), maar de RNodes wel: die alvast opslaan,
        # zodat het LoRa-deel van het steunpunt werkt (ook zonder set aangesloten).
        opgeslagen = instellingen()
        for k in ("rnode_433", "rnode_868", "txpower_433", "txpower_868"):
            opgeslagen[k] = r[k]
        schrijf(RADIO_FILE, opgeslagen)
        maak_reticulum(opgeslagen, net)
        fouten.append("De RNodes zijn wél opgeslagen en Reticulum en de brug zijn herstart; de set (hierboven) nog niet.")
        return fouten, ["rnsd", "noodnet-brug"], r
    fouten += rnode_fouten
    if fouten:
        return fouten, [], r
    schrijf(RADIO_FILE, r)
    rig.schrijf_env(r)
    maak_direwolf(roepnaam, r)
    if rol == "steunpunt":
        maak_reticulum(r, net)
    return [], herstart, r


if __name__ == "__main__":
    import sys
    if "--niveau" in sys.argv:          # door direwolf.service bij het starten
        for x in zet_niveaus():
            print(x, file=sys.stderr)
