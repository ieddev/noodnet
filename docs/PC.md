# Noodnet op een laptop of pc

Wil je Noodnet testen zonder Raspberry Pi? Dan kun je het ook op een laptop of pc met
**Debian, Ubuntu of Linux Mint** installeren. Het is dezelfde software als op de Pi, met
dezelfde beheerpagina, maar dan als programma op je eigen computer:

- **Beide rollen** worden geïnstalleerd: Noodsteunpunt en Eindpost. Er draait er **één tegelijk**;
  je kiest bij het starten welke. Elke rol houdt zijn eigen instellingen (set, poorten, netwerk).
- **Geen hotspot**: de beheerpagina open je op de computer zelf, op **http://localhost:8080**.
- Noodnet start **alleen als jij het start**, niet vanzelf bij het opstarten van de computer.
- **Zoek mijn set**, het tabblad Radio, de testuitzending en de offline kaart werken zoals op de Pi.

Voor een vaste opstelling bij een steunpunt of hulpdienst blijft de Raspberry Pi de bedoeling:
die is zuinig, start vanzelf en heeft een eigen wifi voor de telefoons.

---

## Wat heb je nodig

| | |
|---|---|
| Computer | Laptop of pc met **Debian 12 of nieuwer, Ubuntu 22.04 of nieuwer, of Linux Mint 21 of nieuwer** (64-bit), met internet tijdens het installeren |
| Rechten | Je gebruiker moet **sudo** mogen gebruiken (op Ubuntu en Mint is dat standaard zo) |
| Radio | 2 m-set met interface (bijv. Digirig, SCU-17, of een set met USB zoals de IC-9700) |
| Steunpunt | Eén of twee **RNodes** (433 en/of 868 MHz) via USB |
| Eindpost | Niets extra: het M/ETHANE-scherm opent in je browser |

De pc-versie is nieuw (december 2026) en getest op Ubuntu 24.04 en Zorin OS 18 (gebaseerd op Ubuntu; andere afgeleiden zoals Linux Mint werken op dezelfde manier). Werkt iets niet op jouw
computer, laat het weten via de website.

## Installeren

Open een terminal en typ (dezelfde opdracht als op de Pi):

```bash
bash <(curl -sL https://raw.githubusercontent.com/ieddev/noodnet/main/installeer.sh)
```

De installatie ziet zelf dat het geen Raspberry Pi is. Ze vraagt:

1. je **wachtwoord** (sudo), om pakketten te installeren;
2. de **roepnaam met SSID** voor het steunpunt (bijv. PD3PAM-1) en voor de eindpost (bijv. PD3PAM-2);
3. als het programma *brltty* op je computer staat: of je een **brailleleesregel** gebruikt.
   Zo niet, dan wordt brltty verwijderd: het neemt anders de USB-poort van veel RNodes en
   CAT-kabels over (CH340-chip);
4. een **wachtwoord voor de beheerpagina** (gebruiker *beheer*), voor beide rollen hetzelfde.

De eerste keer duurt het 5 tot 15 minuten, vooral door Node-RED (het M/ETHANE-scherm).
**Log daarna één keer uit en weer in** (of herstart): pas dan heb je toegang tot de USB-poorten.

Op Debian met een root-wachtwoord staat je gebruiker vaak niet in de groep *sudo*. De installatie
zegt dat dan. Doe eenmalig `su -c 'usermod -aG sudo JOUWNAAM'`, log uit en in, en start opnieuw.

## Starten, stoppen en wisselen

In het menu van je computer (zoek op *Noodnet*) staan:

| Menu | Wat gebeurt er |
|---|---|
| **Noodnet steunpunt** | Start deze computer als Noodsteunpunt en opent de beheerpagina |
| **Noodnet eindpost** | Start deze computer als Eindpost en opent de beheerpagina en het M/ETHANE-scherm |
| **Noodnet stoppen** | Stopt Noodnet; instellingen blijven bewaard |
| **Noodnet beheerpagina** | Opent http://localhost:8080 |
| **Noodnet bijwerken** | Haalt de nieuwste versie op (terminal; kan ook met de knop op de beheerpagina) |
| **Noodnet verwijderen** | Haalt Noodnet van je computer (terminal) |

Kies je een rol terwijl de andere draait, dan stopt die eerst. Let op: steunpunt en eindpost hebben
elk hun **eigen radio-instellingen**; stel de set dus voor beide rollen in op het tabblad Radio.
Vindt de eindpost de set niet nadat het steunpunt heeft gedraaid (of andersom), trek dan de USB-kabel
van de set even uit en weer in, of **herstart de computer**. In een terminal kan het ook:

```bash
noodnet start steunpunt
noodnet start eindpost
noodnet stop
noodnet status
```

## Instellen

Daarna gaat alles zoals op de Pi, met de *procedure* ernaast (stap 4 en verder):

1. **Radio**: volg de stappen bovenaan: **Zoek mijn set** en **Gebruiken** (of onderaan *Handmatig
   instellen*: geluidskaart, CAT of RTS, poort). Bij het steunpunt ook de RNode-poorten. Doe dit **voor elke rol apart**: de steunpunt-
   en eindpostinstellingen staan los van elkaar.
2. **Netwerk** (steunpunt) of **Instellingen** (eindpost): het netwerkbestand van je gemeente laden.
3. **Testuitzending** op het tabblad Radio.

**De app voor telefoons:** zolang Noodnet draait, staat op **http://*adres-van-je-computer*:8081**
dezelfde startpagina als op de Pi (http://10.42.0.1), met de knop om de app te downloaden. De app
staat op de computer zelf (`~/noodnet/download`), dus dit werkt ook zonder internet. Op poort 80
draait op een pc vaak al iets anders (zoals nginx); daarom 8081.

De beheerpagina is ook vanaf een ander apparaat in je netwerk te openen (http://*adres-van-je-
computer*:8080, met wachtwoord). Het M/ETHANE-scherm en Node-RED zijn alleen op de computer zelf
te zien (http://localhost:1880/ui).

## Wat Noodnet op een pc anders doet

| Onderwerp | Op een pc |
|---|---|
| Geluidskaart van de set | Zolang Noodnet draait, haalt Noodnet de USB-geluidskaart van de set weg bij het bureaublad (PulseAudio/PipeWire). Zo gaan systeemgeluiden niet de zender in. Na **Noodnet stoppen** is hij er weer. |
| Slaapstand | Noodnet houdt de slaapstand tegen zolang het draait. Werkt dat bij jouw bureaublad niet, zet dan in de energie-instellingen de automatische slaapstand en het dichtklappen uit. |
| USB-poorten | De installatie zorgt dat **ModemManager** van RNodes, CAT-kabels en Digirig afblijft. |
| Reticulum | Noodnet gebruikt een **eigen** Reticulum (instantie *noodnet*, map `~/noodnet/reticulum`). Sideband, NomadNet of MeshChat op dezelfde computer storen dus niet. |
| Klok | Noodnet gebruikt gewoon de klok van je computer. |
| Bijwerken | Op de beheerpagina (**Status** → *Noodnet bijwerken* → **Controleren op nieuwe versie**), of via het menu **Noodnet bijwerken**. Moet er iets aan het systeem veranderen (een nieuw pakket), dan is je wachtwoord nodig: dat kan alleen via het menu. Je systeem zelf wordt niet bijgewerkt. |
| Uitzetten | Geen knop *Pi uitschakelen*: gebruik **Noodnet stoppen**. |

## Waar staat wat

| Map | Inhoud |
|---|---|
| `~/noodnet/steunpunt` | Programma's en instellingen van het steunpunt (radio, netwerk, vrijwilligers) |
| `~/noodnet/eindpost` | Programma's, instellingen en logboek van de eindpost |
| `~/noodnet/reticulum` | Reticulum van het steunpunt, met de **sleutel** (`lxmf/gateway.id`) |
| `~/noodnet/node-red` | Node-RED van de eindpost (M/ETHANE-scherm en kaart) |
| `~/noodnet/kaart` | De offline kaart, **gedeeld** door steunpunt en eindpost: één keer downloaden is genoeg |
| `~/noodnet-bron` | Kopie van GitHub (wordt bij bijwerken vervangen) |

Maak ook hier een **back-up** via de beheerpagina (tabblad Back-up), per rol.

## Verwijderen

Menu **Noodnet verwijderen** (of `noodnet verwijderen`). Je kiest of de map `~/noodnet` met je
instellingen, logboeken en de sleutel van het steunpunt mag blijven staan. De pakketten (Direwolf,
Hamlib, Mosquitto, Node-RED) blijven op je computer; haal ze eventueel weg met `apt`.

## Problemen oplossen

| Probleem | Oplossing |
|---|---|
| Set of RNode niet in de lijst | Uit- en ingelogd na de installatie? Kijk met `ls -l /dev/serial/by-id/`. Staat hij er niet: andere USB-kabel of -poort. |
| RNode of CAT-kabel met CH340 verdwijnt meteen | brltty staat er nog: `sudo apt remove brltty`, kabel opnieuw insteken. |
| Direwolf staat uit (rood) | Geluidskaart gekozen op tabblad Radio? Zit de interface in de computer? Kijk met `journalctl --user -u direwolf`. |
| Beheerpagina opent niet | `noodnet status`. Draait er al iets anders op poort 8080? |
| Aanmelding komt niet aan (*nog onbekend*, *Path not found*) | RNodes goed gekozen (tabblad Radio)? App na het scannen van een nieuwe kaart helemaal afsluiten en opnieuw starten. In de app in Conversations op het antenne-icoon (*Announce*) tikken en opnieuw aanmelden. |
| Geen M/ETHANE-scherm | Draait er al een eigen Node-RED op poort 1880 (`sudo systemctl stop nodered`)? Kijk met `journalctl --user -u nodered`. |
| Set niet gevonden na wisselen van rol | Radio-instellingen voor deze rol ingevuld? USB-kabel van de set even uit en in, of de computer herstarten. |
| Logboek van een dienst | `journalctl --user -u <dienst>`, bijv. `noodnet-brug`, `rnsd`, `noodnet-eindpost` |
