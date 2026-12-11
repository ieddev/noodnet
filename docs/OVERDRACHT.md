# Noodnet voor veiligheidsregio's: overdraagbaarheid

Noodnet is een off-grid meldingennet: getrainde vrijwilligers melden met een Android-telefoon en een
kleine LoRa-radio (RNode) een M/ETHANE-melding aan een Noodsteunpunt in de wijk. Het steunpunt stuurt
die melding over de radio door naar een Eindpost bij de hulpdienst, waar hij op een scherm en een kaart
verschijnt, met bevestiging van ontvangst. Er is geen stroomnet, internet of mobiel netwerk voor nodig.

Op dit moment verzorgen **zendamateurs** de radioverbinding tussen steunpunt en eindpost. Dit document
legt uit dat Noodnet daar niet aan vastzit: wat een veiligheidsregio (VR) zou moeten veranderen om
Noodnet **zelf** te gebruiken, op een eigen frequentie of zonder zendamateurs, en wat daarbij nog open
staat. Het is geschreven voor wie bij een VR over informatievoorziening of crisiscommunicatie gaat.

**Kort:** alleen de verbinding tussen steunpunt en eindpost hangt aan de amateurband. Die verbinding is
gewone packetradio en kan op een eigen kanaal van de VR draaien. Alle software is openbaar. Het is
ontworpen om over te dragen, maar dat is nog niet in de praktijk getest.

---

## Hoe Noodnet nu werkt

| Schakel | Wie | Techniek | Vergunning |
|---|---|---|---|
| Vrijwilliger → steunpunt | Getrainde burger, geen zendamateur | Telefoon met Noodnet-app + RNode (LoRa, 433 of 868 MHz), Reticulum/LXMF, versleuteld | Geen: vrije ISM-banden |
| Steunpunt → eindpost | Zendamateur | Raspberry Pi of laptop + 2 m-set, packetradio (AX.25, 1200 Bd), leesbare tekst | Amateurvergunning |
| Eindpost | Bij de hulpdienst, bediend door de zendamateur | Raspberry Pi of laptop, scherm met meldingen, kaart en logboek | — |

Zie ook de presentaties en handleidingen op [GitHub](https://github.com/ieddev/noodnet) en
[noodnet.ied.nl](https://noodnet.ied.nl).

## Wat hangt aan de zendamateur

Drie dingen, en meer niet:

1. **De frequentie.** Steunpunt en eindpost praten op de 2 m-amateurband (144–146 MHz). Daar mag alleen
   een zendamateur zenden.
2. **De regels van die band.** Op de amateurband mag niet versleuteld worden en moet de roepnaam van de
   zendamateur bij elk bericht. Daarom is de melding op 2 m leesbare tekst.
3. **De bediening.** De zendamateur zet het steunpunt en de eindpost op, keurt vrijwilligers goed en
   houdt de radio in de gaten.

De vrijwilligers, de app, de LoRa-kant, de meldingen zelf, het scherm, de kaart en het logboek hebben
niets met de amateurband te maken.

## Mogelijkheid A: eigen frequentie van de veiligheidsregio

De verbinding tussen steunpunt en eindpost is gewone packetradio (AX.25) over FM. Dat werkt op elke
FM-set met een geluidsaansluiting, ook op professionele portofoons en mobilofoons. Noodnet is getest
met onder meer een **Motorola GM340** (een professionele mobilofoon), een Icom IC-9700, een Yaesu FT-818
en een Baofeng, steeds met een geluidsinterface (Digirig) of de USB-aansluiting van de set.

Een VR kan dus een eigen VHF- of UHF-kanaal gebruiken, met een eigen vergunning van de Rijksinspectie
Digitale Infrastructuur (RDI). Dan:

- hoeft er **geen zendamateur** meer bij;
- mag de verbinding **versleuteld** worden (de inhoud; het adres blijft leesbaar zodat herhalingen en
  bevestigingen werken);
- bepaalt de VR zelf wie er mag zenden en meelezen.

**Wat er in de software moet veranderen:**

| Onderdeel | Nu | Aanpassen |
|---|---|---|
| Frequentiekeuze | Alleen het digitale segment van de 2 m-amateurband (144,8125–144,9875 MHz, raster 12,5 kHz) | Frequentielijst uit het netwerkbestand van de VR, met het raster van de eigen kanalen |
| Stationsnaam op de radio | Roepnaam van de zendamateur (bijv. PD3PAM-1) | Stationsnaam volgens de vergunning van de VR (AX.25 kent namen van maximaal 6 tekens plus een nummer) |
| Versleuteling op de radio | Niet toegestaan, niet ingebouwd | Inhoud versleutelen met een sleutel per regio, aan te zetten in het netwerkbestand zodat alle posten tegelijk omschakelen |
| Set-instellingen | Voorbeelden voor amateursets | Voorbeelden voor de sets van de VR (kanaal programmeren, geen CTCSS, kanaalbreedte gelijk op alle posten) |

Dit zijn overzichtelijke aanpassingen in bestaande onderdelen; het meldingenprotocol, de herhalingen en
bevestigingen, het scherm en de app blijven hetzelfde. Een melding is op 1200 baud enkele seconden
zendtijd.

## Mogelijkheid B: zonder aparte radioverbinding

De vrijwilliger-kant gebruikt **Reticulum**, een open netwerkstack die over LoRa, seriële verbindingen,
IP en andere media kan werken, met versleuteling en ontvangstbewijzen ingebouwd. In plaats van de
omzetting naar leesbare packetradio kan de eindpost ook zelf aan dat Reticulum-net deelnemen, bijvoorbeeld:

- over een **LoRa-ruggengraat** van steunpunten en hoog geplaatste doorgeefstations;
- over **IP**, zolang een (eigen) netwerk werkt, met LoRa als terugvaloptie.

Dat vraagt een grotere aanpassing: de eindpost krijgt dan een eigen Reticulum-ontvanger in plaats van de
packetradio-ontvanger. Het voordeel is één techniek van begin tot eind, overal versleuteld. Het nadeel is
dat LoRa per verbinding minder ver reikt dan een VHF-set op een mast, zodat er meer doorgeefstations nodig
zijn.

## Beheer zonder zendamateurs

| Rol | Nu | Kan ook |
|---|---|---|
| Beheerder van een steunpunt (vrijwilligers goedkeuren, berichten aan allen, steunpunt aan/uit) | Zendamateur | Elke getrainde medewerker of vrijwilliger: gaat via een webpagina en de app |
| Technisch beheer (installeren, bijwerken, sets instellen) | Zendamateur | Technisch medewerker of leverancier; installatie is één opdracht, bijwerken één knop |
| Netwerkbestand (welke eindposten, frequenties, instellingen per gemeente) | Een supervisor per gemeente | Functionaris van de VR |

Er zijn handleidingen voor elke rol (procedure, beheerder, vrijwilliger) en een testplan om af te
vinken, allemaal als PDF.

## Licenties en eigendom

| Onderdeel | Licentie | Wat betekent dat voor een VR |
|---|---|---|
| Noodnet-software (steunpunt, eindpost, installatie) | EUPL 1.2 | Vrij te gebruiken, aan te passen en te laten beheren; aanpassingen die worden verspreid, blijven open |
| Handleidingen | CC BY-SA 4.0 | Vrij te gebruiken en aan te passen, met bronvermelding |
| App (gebaseerd op Sideband van Mark Qvist) | CC BY-NC-SA 4.0 | Gratis te gebruiken en te verspreiden, nooit tegen betaling |
| Reticulum (netwerkstack) | Reticulum License | Vrij te gebruiken; niet voor systemen die schade toebrengen |

Dit is een samenvatting, geen juridisch advies; de licentieteksten staan op GitHub.

## Wat er nog niet is

- **Niet getest buiten de amateurband.** Mogelijkheid A en B zijn ontwerpen, nog geen beproefde opstellingen.
- **Pilotfase.** Noodnet is getest door een kleine groep, nog niet in een oefening met hulpdiensten.
- **Afhankelijk van open-sourceprojecten.** Reticulum en Sideband worden door anderen ontwikkeld. Een nieuwe
  versie kan het samenwerken tussen app en steunpunt veranderen (dat gebeurde in december 2026); Noodnet
  zet daarom vaste versies vast en test voor het ophogen. Een VR die Noodnet overneemt, moet dat beheer ook
  beleggen.
- **Alleen Android** voor de vrijwilligers.
- **Bereik van LoRa** is enkele kilometers per verbinding; genoeg steunpunten, hoog opgesteld, zijn nodig.

## Voorstel: samen proberen

1. **Kennismaken en demonstreren**: een steunpunt en een eindpost op tafel, een melding van telefoon tot scherm.
2. **Oefening in één gemeente**: met vrijwilligers en een eindpost bij de VR, nog op de amateurband.
3. **Eigen kanaal**: met een vergunning van de RDI de verbinding steunpunt–eindpost naar een kanaal van de VR,
   met versleuteling.
4. **Evalueren**: wat werkt, wat ontbreekt, wie het beheer op zich neemt.

Contact: Gert de Haan, PD3PAM · [noodnet.ied.nl](https://noodnet.ied.nl) · ieddev@gmail.com ·
[github.com/ieddev/noodnet](https://github.com/ieddev/noodnet)
