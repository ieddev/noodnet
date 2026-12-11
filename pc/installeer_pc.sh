#!/bin/bash
# =============================================================================
#  Noodnet - installatie en bijwerken op een laptop of pc (Debian, Ubuntu, Linux Mint)
#
#  Wordt gestart door installeer.sh als die merkt dat dit geen Raspberry Pi is:
#
#     bash <(curl -sL https://raw.githubusercontent.com/ieddev/noodnet/main/installeer.sh)
#
#  Beide rollen (steunpunt en eindpost) worden geïnstalleerd; er draait er één tegelijk.
#  Starten en wisselen via het menu (Noodnet steunpunt / Noodnet eindpost) of 'noodnet start ...'.
#  Nog een keer draaien = bijwerken (instellingen blijven bewaard). Alles opnieuw: --opnieuw
#
#  Anders dan op de Pi: geen hotspot, geen eigen gebruiker 'noodnet', geen diensten die bij het
#  opstarten van de computer starten, en Raspberry Pi OS wordt niet bijgewerkt.
# =============================================================================
set -e
REPO="https://github.com/ieddev/noodnet"
RAW="https://raw.githubusercontent.com/ieddev/noodnet/main"
BRON="$HOME/noodnet-bron"
BASIS="$HOME/noodnet"
VENV="$HOME/noodnet-venv"
NR="$BASIS/node-red"
RNS="$BASIS/reticulum"

rood()  { printf '\033[1;31m%s\033[0m\n' "$*"; }
groen() { printf '\033[1;32m%s\033[0m\n' "$*"; }
stap()  { printf '\n\033[1;34m== %s\033[0m\n' "$*"; }

[ "$(id -u)" = "0" ] && { rood "Start dit NIET met sudo, maar als je eigen gebruiker."; exit 1; }
# shellcheck disable=SC1091
. /etc/os-release
case " $ID $ID_LIKE " in
  *" debian "*|*" ubuntu "*) ;;
  *) rood "Deze installatie is voor Debian, Ubuntu en Linux Mint (gevonden: $PRETTY_NAME)."; exit 1 ;;
esac
command -v systemctl >/dev/null 2>&1 || { rood "systemd ontbreekt; Noodnet heeft systemd nodig."; exit 1; }
# sudo alleen als het nodig is: bij bijwerken (ook via de knop op de beheerpagina, zonder terminal)
# is er meestal niets aan het systeem te veranderen.
SUDO_KLAAR=0
zorg_sudo() {
  [ "$SUDO_KLAAR" = 1 ] && return 0
  if [ -t 0 ]; then
    if ! sudo true; then
      # Op Debian staat je gebruiker niet altijd in de groep sudo (als er een root-wachtwoord is)
      rood "Je gebruiker mag geen sudo gebruiken. Doe dit eenmalig (met het root-wachtwoord):"
      echo  "     su -c 'usermod -aG sudo $(id -un)'"
      echo  "   Log daarna uit en weer in, en start de installatie opnieuw."
      exit 1
    fi
  elif ! sudo -n true 2>/dev/null; then
    rood "Voor deze stap is je wachtwoord nodig (sudo). Werk bij via het menu 'Noodnet bijwerken'"
    rood "(dat opent een terminal) of typ in een terminal: noodnet-bijwerken"
    exit 3
  fi
  SUDO_KLAAR=1
}
[ -t 0 ] && zorg_sudo

# Een Pi-installatie in ~/noodnet niet overschrijven
if [ -f "$BASIS/rol" ] && [ ! -d "$BASIS/steunpunt" ]; then
  rood "In $BASIS staat een Raspberry Pi-installatie van Noodnet. Verplaats die map eerst."; exit 1
fi

# ---------------------------------------------------------------------------
# 1. Vragen (alleen de eerste keer of met --opnieuw)
# ---------------------------------------------------------------------------
OPNIEUW=0; [ "$1" = "--opnieuw" ] && OPNIEUW=1
NIEUW=0
if [ ! -f "$BASIS/steunpunt/steunpunt_instellingen.json" ] || [ ! -f "$BASIS/eindpost/eindpost_instellingen.json" ] \
   || [ "$OPNIEUW" = "1" ]; then
  NIEUW=1
  clear || true
  cat <<TXT
 ===========================================================
   NOODNET - installatie op deze computer ($PRETTY_NAME)
 ===========================================================
   Je kunt deze computer gebruiken als Noodsteunpunt OF als
   Eindpost (niet tegelijk). Beide worden geïnstalleerd; je
   kiest bij het starten welke rol actief is.

   De installatie vraagt een paar keer je wachtwoord (sudo)
   om pakketten te installeren.
TXT
  roepnaam() {
    local v
    while true; do
      read -r -p "   $1 " v
      v="$(echo "$v" | tr '[:lower:]' '[:upper:]' | tr -d ' ')"
      [[ "$v" =~ ^[A-Z0-9]{3,6}-([0-9]|1[0-5])$ ]] && { echo "$v"; return; }
      rood "   Gebruik roepnaam-streepje-SSID, bijvoorbeeld PD3PAM-1" >&2
    done
  }
  RN_SP="$(roepnaam "Roepnaam met SSID als STEUNPUNT (bijv. PD3PAM-1):")"
  RN_EP="$(roepnaam "Roepnaam met SSID als EINDPOST  (bijv. PD3PAM-2):")"
  [ "$RN_SP" = "$RN_EP" ] && rood "   Let op: gebruik bij voorkeur een ander SSID voor steunpunt en eindpost."
fi
mkdir -p "$BASIS"
touch "$BASIS/pc"

# ---------------------------------------------------------------------------
# 2. Pakketten (alleen wat Noodnet nodig heeft; je systeem zelf wordt niet bijgewerkt)
# ---------------------------------------------------------------------------
export DEBIAN_FRONTEND=noninteractive
APT_OPT=(-y -qq -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold)
stap "Pakketten controleren"
PAKKETTEN="git python3 python3-venv direwolf alsa-utils curl libhamlib-utils mosquitto mosquitto-clients iproute2 libnotify-bin xdg-utils"
ONTBREEKT=""
for p in $PAKKETTEN; do dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q "ok installed" || ONTBREEKT="$ONTBREEKT $p"; done
if [ -n "$ONTBREEKT" ]; then
  echo "   installeren:$ONTBREEKT"
  zorg_sudo
  sudo apt-get update -qq
  sudo -E apt-get install "${APT_OPT[@]}" $ONTBREEKT
else
  echo "   alles aanwezig"
fi
# De Debian-dienst van Direwolf zelf niet gebruiken (Noodnet start Direwolf met zijn eigen instellingen)
if systemctl list-unit-files direwolf.service >/dev/null 2>&1 && systemctl is-enabled -q direwolf 2>/dev/null; then
  zorg_sudo; sudo systemctl disable --now direwolf || true
fi
GROEP_NIEUW=0
for g in dialout audio plugdev; do
  if getent group "$g" >/dev/null && ! id -nG "$(id -un)" | tr ' ' '\n' | grep -qx "$g"; then
    zorg_sudo; sudo usermod -aG "$g" "$(id -un)"; GROEP_NIEUW=1
  fi
done

stap "USB-poorten vrijhouden voor de set en de RNodes"
# ModemManager probeert USB-seriële poorten als modem te gebruiken; dat stoort RNodes en CAT
UDEV_TMP=$(mktemp)
cat > "$UDEV_TMP" <<'UDEV'
# Noodnet: ModemManager laat deze USB-seriële chips met rust (RNodes, CAT-kabels, Digirig, SCU-17)
ATTRS{idVendor}=="1a86", ENV{ID_MM_DEVICE_IGNORE}="1"
ATTRS{idVendor}=="10c4", ENV{ID_MM_DEVICE_IGNORE}="1"
ATTRS{idVendor}=="0403", ENV{ID_MM_DEVICE_IGNORE}="1"
ATTRS{idVendor}=="067b", ENV{ID_MM_DEVICE_IGNORE}="1"
ATTRS{idVendor}=="303a", ENV{ID_MM_DEVICE_IGNORE}="1"
ATTRS{idVendor}=="239a", ENV{ID_MM_DEVICE_IGNORE}="1"
ATTRS{idVendor}=="2e8a", ENV{ID_MM_DEVICE_IGNORE}="1"
UDEV
if ! cmp -s "$UDEV_TMP" /etc/udev/rules.d/99-noodnet.rules; then
  zorg_sudo
  sudo install -d -m 0755 /etc/udev/rules.d
  sudo install -m 0644 "$UDEV_TMP" /etc/udev/rules.d/99-noodnet.rules
  sudo udevadm control --reload-rules 2>/dev/null || true
fi
rm -f "$UDEV_TMP"
# brltty (brailleleesregels) pakt op Ubuntu en Mint de CH340-chip van veel RNodes en CAT-kabels af
# De keuze wordt onthouden in ~/noodnet/brltty: wie een brailleleesregel gebruikt, krijgt geen melding meer.
BR_KEUZE="$(cat "$BASIS/brltty" 2>/dev/null || true)"
if dpkg-query -W -f='${Status}' brltty 2>/dev/null | grep -q "ok installed" && [ "$BR_KEUZE" != "houden" ]; then
  if [ -t 0 ]; then
    echo "   Het programma brltty (voor brailleleesregels) staat op deze computer. Het neemt de USB-"
    echo "   poort van veel RNodes en CAT-kabels over (CH340-chip), waardoor die niet werken."
    read -r -p "   Gebruik je een brailleleesregel? [j/N] " BR
    if [ "$BR" = "j" ] || [ "$BR" = "J" ]; then
      echo houden > "$BASIS/brltty"
      echo "   brltty blijft staan. RNodes en kabels met een CH340-chip werken dan mogelijk niet."
    else
      zorg_sudo; sudo apt-get remove -y -qq brltty && echo "   brltty verwijderd." && echo weg > "$BASIS/brltty"
    fi
  else
    rood "   brltty staat op deze computer; RNodes en kabels met een CH340-chip werken dan mogelijk niet."
    rood "   Geen brailleleesregel? Werk dan bij via het menu 'Noodnet bijwerken' (dan wordt het gevraagd)"
    rood "   of typ in een terminal: sudo apt remove brltty"
  fi
fi

stap "Python-omgeving"
[ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q -r "$BRON/gemeenschappelijk/vereisten.txt" paho-mqtt   # vaste versies, zie dat bestand

# ---------------------------------------------------------------------------
# 3. Programma's: een map per rol (elk met eigen instellingen)
# ---------------------------------------------------------------------------
stap "Noodnet-programma's naar $BASIS"
mkdir -p "$BASIS/bin"
cp "$BRON"/pc/bin/* "$BASIS/bin/" && chmod +x "$BASIS"/bin/*
VERSIE="$(git -C "$BRON" log -1 --format='%h %cd' --date=format:'%Y-%m-%d')"
for ROL in steunpunt eindpost; do
  M="$BASIS/$ROL"
  mkdir -p "$M/leaflet" "$M/diensten"
  cp "$BRON"/gemeenschappelijk/*.py "$BRON"/gemeenschappelijk/*.sh "$M"/
  cp "$BRON"/gemeenschappelijk/setprofielen-meegeleverd.json "$M"/   # setprofielen zonder internet
  cp "$BRON"/gemeenschappelijk/leaflet/* "$M/leaflet/"
  cp "$BRON/$ROL"/*.py "$M"/
  cp "$BRON/$ROL"/*.sh "$M"/ 2>/dev/null || true
  echo "$ROL" > "$M/rol"
  echo "$VERSIE" > "$M/versie.txt"
  # Diensten: alleen wat op een pc nodig is (geen hotspot, downloadpagina of Pi-onderhoud)
  rm -f "$M"/diensten/*.service
  cp "$BRON"/gemeenschappelijk/diensten/direwolf.service "$BRON"/gemeenschappelijk/diensten/noodnet-rigctld.service "$M/diensten/"
  for f in "$BRON/$ROL"/diensten/*.service; do cp "$f" "$M/diensten/"; done
  [ "$ROL" = eindpost ] && cp "$BRON/pc/diensten/nodered.service" "$M/diensten/"
  cp "$BRON/pc/diensten/noodnet-wakker.service" "$M/diensten/"
  # Startpagina met app-download: op een pc poort 8081 (poort 80 vraagt root en is vaak al bezet)
  sed -e "/^AmbientCapabilities/d" -e "s#download_server.py 80#download_server.py 8081#" \
      -e "s#(poort 80)#(poort 8081)#" "$BRON/gemeenschappelijk/diensten/noodnet-download.service" > "$M/diensten/noodnet-download.service"
  cp "$BRON/pc/diensten/noodnet-bijwerken.service" "$M/diensten/"
done
# Eén map met de app (APK) voor beide rollen: ~/noodnet/download
mkdir -p "$BASIS/download"
for ROL in steunpunt eindpost; do
  D="$BASIS/$ROL/download"
  [ -L "$D" ] && continue
  [ -d "$D" ] && { cp -n "$D"/* "$BASIS/download/" 2>/dev/null || true; rm -rf "$D"; }
  ln -s ../download "$D"
done
stap "Nieuwste app (APK) ophalen voor de startpagina"
if curl -fsSL "$REPO/releases/latest/download/noodnet.apk" -o "$BASIS/download/noodnet.apk.nieuw"; then
  mv "$BASIS/download/noodnet.apk.nieuw" "$BASIS/download/noodnet.apk"
  curl -fsSL "$REPO/releases/latest/download/versie.txt" -o "$BASIS/download/versie.txt" 2>/dev/null || true
  echo "   app opgehaald ($(du -h "$BASIS/download/noodnet.apk" | cut -f1))"
else
  rm -f "$BASIS/download/noodnet.apk.nieuw"
  echo "   geen app gevonden op GitHub (nog geen release?); de startpagina toont dan geen downloadknop"
fi

# Eén offline kaart voor beide rollen (zelfde computer, zelfde plek): ~/noodnet/kaart
mkdir -p "$BASIS/kaart"
for ROL in steunpunt eindpost; do
  K="$BASIS/$ROL/kaart"
  [ -L "$K" ] && continue
  if [ -d "$K" ]; then
    if [ -z "$(ls -A "$BASIS/kaart")" ] && [ -f "$K/kaart.json" ]; then
      mv "$K"/* "$BASIS/kaart/" 2>/dev/null || true      # bestaande kaart van deze rol wordt de gedeelde
      echo "   Offline kaart van de $ROL wordt nu door beide rollen gebruikt."
    fi
    rm -rf "$K"
  fi
  ln -s ../kaart "$K"
done
[ -f "$BASIS/steunpunt/noodnet_netwerk.json" ] || cp "$BRON/steunpunt/noodnet_netwerk.voorbeeld.json" "$BASIS/steunpunt/noodnet_netwerk.json"

export NOODNET_PC=1 NOODNET_RNS_DIR="$RNS"
if [ "$NIEUW" = "1" ]; then
  [ -f "$BASIS/steunpunt/steunpunt_instellingen.json" ] || \
    printf '{\n  "steunpunt_naam": "Noodsteunpunt %s",\n  "roepnaam": "%s",\n  "witte_lijst_modus": "aan",\n  "beheerders": []\n}\n' "$RN_SP" "$RN_SP" > "$BASIS/steunpunt/steunpunt_instellingen.json"
  [ -f "$BASIS/eindpost/eindpost_instellingen.json" ] || \
    printf '{\n  "eindpost_naam": "Eindpost %s",\n  "roepnaam": "%s",\n  "disciplines": ["alle"],\n  "mqtt_broker": "127.0.0.1"\n}\n' "$RN_EP" "$RN_EP" > "$BASIS/eindpost/eindpost_instellingen.json"
fi
for ROL in steunpunt eindpost; do
  M="$BASIS/$ROL"
  if [ ! -f "$M/direwolf.conf" ]; then
    RN_NU="$("$VENV/bin/python" -c "import json;print(json.load(open('$M/${ROL}_instellingen.json')).get('roepnaam','N0CALL'))" 2>/dev/null || echo N0CALL)"
    (cd "$M" && "$VENV/bin/python" -c "
import noodnet_radio as r
k, p = r.raad_aan(r.geluidskaarten(), r.seriele_poorten())
inst = r.instellingen(); inst.update(geluidskaart=k, ptt_poort=p)
r.maak_direwolf('$RN_NU', inst)
print('   $ROL: direwolf.conf, geluidskaart', k or '? (kiezen op tabblad Radio)')")
  fi
done
if [ ! -f "$RNS/config" ]; then
  (cd "$BASIS/steunpunt" && "$VENV/bin/python" -c "
import json, noodnet_radio as r
r.maak_reticulum(r.instellingen(), json.load(open('noodnet_netwerk.json')))
print('   Reticulum-config gemaakt (eigen instantie, los van andere Reticulum-programma\'s).')")
fi

# ---------------------------------------------------------------------------
# 4. Eindpost: Mosquitto en Node-RED
# ---------------------------------------------------------------------------
stap "MQTT (Mosquitto, alleen op deze computer)"
if ! cmp -s "$BRON/eindpost/mosquitto_noodnet.conf" /etc/mosquitto/conf.d/noodnet.conf; then
  zorg_sudo
  sudo install -m 0644 "$BRON/eindpost/mosquitto_noodnet.conf" /etc/mosquitto/conf.d/noodnet.conf
  { sudo systemctl enable -q mosquitto && sudo systemctl restart mosquitto; } || rood "   Mosquitto start niet; zie: systemctl status mosquitto"
else
  echo "   ingesteld"
fi

stap "Node-RED voor het M/ETHANE-scherm (de eerste keer 5-15 minuten)"
NR_NIEUW=0
if ! command -v node-red >/dev/null 2>&1; then
  zorg_sudo
  NR_TMP=$(mktemp)
  if curl -fsSL "https://raw.githubusercontent.com/node-red/linux-installers/master/deb/update-nodejs-and-nodered" -o "$NR_TMP" \
      && head -1 "$NR_TMP" | grep -q '^#!'; then
    bash "$NR_TMP" --confirm-install --skip-pi --no-init </dev/null || true
    NR_NIEUW=1
  else
    rood "   Node-RED kon niet gedownload worden. Draai noodnet-bijwerken later opnieuw."
  fi
  rm -f "$NR_TMP"
fi
# De systeemdienst van Node-RED niet gebruiken: Noodnet start zijn eigen Node-RED alleen als eindpost
if [ "$NR_NIEUW" = "1" ] && systemctl list-unit-files nodered.service >/dev/null 2>&1; then
  sudo systemctl disable --now nodered 2>/dev/null || true
fi
if command -v node-red >/dev/null 2>&1; then
  mkdir -p "$NR"
  [ -f "$NR/package.json" ] || printf '{\n  "name": "noodnet-node-red",\n  "description": "Node-RED voor de Noodnet-eindpost",\n  "version": "0.0.1",\n  "private": true,\n  "dependencies": {}\n}\n' > "$NR/package.json"
  if [ ! -f "$NR/settings.js" ]; then
    cat > "$NR/settings.js" <<'JS'
// Node-RED voor de Noodnet-eindpost op een pc. Alleen bereikbaar op deze computer zelf
// (uiHost 127.0.0.1): de editor heeft geen wachtwoord.
module.exports = {
    uiPort: 1880,
    uiHost: "127.0.0.1",
    flowFile: "flows.json",
    credentialSecret: false,
    // Noodnet: meldingenlijst bewaren over een herstart
    contextStorage: { default: { module: "localfilesystem", config: { flushInterval: 5 } } },
    logging: { console: { level: "info", metrics: false, audit: false } },
    editorTheme: { projects: { enabled: false } },
    functionExternalModules: true
};
JS
  fi
  (cd "$NR" && npm install --no-fund --no-audit --silent node-red-dashboard node-red-contrib-web-worldmap >/dev/null 2>&1) \
    || rood "   Dashboard of Worldmap kon niet geïnstalleerd worden; draai noodnet-bijwerken later opnieuw."
  if [ ! -s "$NR/flows.json" ]; then
    cp "$BRON/eindpost/methane_scherm_flow.json" "$NR/flows.json"
    echo "   M/ETHANE-scherm in Node-RED gezet."
  fi
  python3 - "$NR/flows.json" "$BRON/eindpost/kaart_flow.json" <<'PY3'
import json, shutil, sys
pad, nieuw = sys.argv[1], sys.argv[2]
try:
    flows = json.load(open(pad, encoding="utf-8"))
except (OSError, ValueError):
    print("   Let op: flows.json van Node-RED niet leesbaar; kaartflow niet toegevoegd."); sys.exit(0)
kaart = json.load(open(nieuw, encoding="utf-8"))
TAB = "nn_kaart_tab"
had_tab = any(n.get("id") == TAB for n in flows)
oud = [n for n in flows if n.get("id") == TAB or n.get("z") == TAB]
if had_tab and sorted(json.dumps(n, sort_keys=True) for n in oud) == \
        sorted(json.dumps(n, sort_keys=True) for n in kaart if n.get("id") == TAB or n.get("z") == TAB):
    sys.exit(0)
shutil.copyfile(pad, pad + ".voor-kaart")
flows = [n for n in flows if not (n.get("id") == TAB or n.get("z") == TAB)]
ids = {n.get("id") for n in flows}
flows += [n for n in kaart if n.get("id") not in ids]
json.dump(flows, open(pad, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("   Kaart met meldingen in Node-RED " + ("bijgewerkt." if had_tab else "gezet."))
PY3
else
  rood "   Node-RED ontbreekt: de eindpost werkt, maar zonder M/ETHANE-scherm. Draai later noodnet-bijwerken."
fi

# ---------------------------------------------------------------------------
# 5. Opdrachten, menu en wachtwoord
# ---------------------------------------------------------------------------
stap "Opdrachten en menu"
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/scalable/apps"
install -m 0755 "$BRON/pc/noodnet" "$HOME/.local/bin/noodnet"
cat > "$HOME/.local/bin/noodnet-bijwerken" <<EOB
#!/bin/bash
exec bash <(curl -sL $RAW/installeer.sh) "\$@"
EOB
chmod +x "$HOME/.local/bin/noodnet-bijwerken"
install -m 0644 "$BRON/pc/noodnet.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/noodnet.svg"
NN="$HOME/.local/bin/noodnet"
menu() {   # bestand, naam, uitleg, opdracht, terminal
  cat > "$HOME/.local/share/applications/$1.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=$2
Comment=$3
Exec=$4
Icon=noodnet
Terminal=$5
Categories=X-Noodnet;
DESK
}
menu noodnet-steunpunt "Noodnet steunpunt" "Deze computer als Noodsteunpunt starten" "$NN start steunpunt" false
menu noodnet-eindpost  "Noodnet eindpost"  "Deze computer als Eindpost starten (met M/ETHANE-scherm)" "$NN start eindpost" false
menu noodnet-stop      "Noodnet stoppen"   "Noodnet stoppen (instellingen blijven bewaard)" "$NN stop" false
menu noodnet-beheer    "Noodnet beheerpagina" "Beheerpagina openen" "$NN open" false
menu noodnet-bijwerken "Noodnet bijwerken" "Noodnet bijwerken naar de nieuwste versie" \
     "bash -c '$HOME/.local/bin/noodnet-bijwerken; echo; read -r -p \"Klaar. Druk op Enter om te sluiten.\" x'" true
menu noodnet-verwijderen "Noodnet verwijderen" "Noodnet van deze computer halen" \
     "bash -c '$NN verwijderen; echo; read -r -p \"Druk op Enter om te sluiten.\" x'" true
# Eigen map 'Noodnet' in het menu (Cinnamon, MATE, Xfce, KDE; GNOME toont gewoon de iconen)
mkdir -p "$HOME/.config/menus/applications-merged" "$HOME/.local/share/desktop-directories"
cat > "$HOME/.local/share/desktop-directories/noodnet.directory" <<'DIR'
[Desktop Entry]
Type=Directory
Name=Noodnet
Comment=Noodsteunpunt en Eindpost
Icon=noodnet
DIR
cat > "$HOME/.config/menus/applications-merged/noodnet.menu" <<'MENU'
<!DOCTYPE Menu PUBLIC "-//freedesktop//DTD Menu 1.0//EN" "http://www.freedesktop.org/standards/menu-spec/1.0/menu.dtd">
<Menu>
  <Name>Applications</Name>
  <Menu>
    <Name>Noodnet</Name>
    <Directory>noodnet.directory</Directory>
    <Include><Category>X-Noodnet</Category></Include>
  </Menu>
</Menu>
MENU
update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true

if [ ! -f "$BASIS/steunpunt/web_wachtwoord.json" ] || [ ! -f "$BASIS/eindpost/web_wachtwoord.json" ]; then
  stap "Wachtwoord voor de beheerpagina (gebruiker: beheer; voor steunpunt en eindpost)"
  if [ -f "$BASIS/steunpunt/web_wachtwoord.json" ]; then
    cp "$BASIS/steunpunt/web_wachtwoord.json" "$BASIS/eindpost/"
  elif [ -f "$BASIS/eindpost/web_wachtwoord.json" ]; then
    cp "$BASIS/eindpost/web_wachtwoord.json" "$BASIS/steunpunt/"
  else
    until (cd "$BASIS/steunpunt" && "$VENV/bin/python" noodnet_web.py --wachtwoord); do rood "   Probeer opnieuw."; done
    cp "$BASIS/steunpunt/web_wachtwoord.json" "$BASIS/eindpost/"
  fi
fi

# ---------------------------------------------------------------------------
# 6. Klaar
# ---------------------------------------------------------------------------
if [ "$NIEUW" = "1" ]; then
  stap "Klaar"
  cat <<TXT

   Starten via het menu van je computer:
     - Noodnet steunpunt     (deze computer als Noodsteunpunt)
     - Noodnet eindpost      (deze computer als Eindpost, met M/ETHANE-scherm)
     - Noodnet stoppen
   of in een terminal:  noodnet start steunpunt | noodnet start eindpost | noodnet stop

   Beheerpagina: http://localhost:8080   (gebruiker: beheer)
   Startpagina met de app voor telefoons: http://<adres-van-deze-computer>:8081
     -> tabblad Radio: Zoek mijn set, geluidskaart en (steunpunt) RNode-poorten kiezen.
   Zet de slaapstand van je computer uit zolang Noodnet draait.
   Bijwerken: menu 'Noodnet bijwerken' of  noodnet-bijwerken
TXT
  if [ "$GROEP_NIEUW" = "1" ]; then rood "   Log nu eerst uit en weer in (of herstart de computer): pas dan heb je toegang tot de USB-poorten."; fi
else
  stap "Bijwerken: actieve rol opnieuw starten"
  if [ -f "$BASIS/actief" ]; then "$HOME/.local/bin/noodnet" herstart || true; else echo "   Noodnet staat uit; start het via het menu."; fi
  groen "   Bijgewerkt naar $VERSIE. Instellingen zijn bewaard."
fi
