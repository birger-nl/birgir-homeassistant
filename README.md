# Birgir P2000 voor Home Assistant

**P2000-meldingen van je kazerne in Home Assistant. Geen polling maar push: Birgir stuurt een melding door zodra hij binnenkomt.**

![Dashboard met de laatste uitruk, de inzetten op de kaart en de kazerne](docs/dashboard.png)

Laat de lampen aangaan bij een P1, laat de melding voorlezen met de plek erbij, of hang een kazernescherm aan de muur.

## Wat is er anders?

| | Birgir | Integratie op een RSS-feed |
|---|---|---|
| **Hoe een melding binnenkomt** | **Push: meteen, over een open verbinding** | Polling: steeds opnieuw de feed ophalen, bijvoorbeeld elke 30 seconden |
| Volgen | Je kazerne op naam, of een filter dat je in Birgir bewaarde | Filters op regio, dienst, capcode of tekst |
| Op de kaart van Home Assistant | Elke inzet van de afgelopen dagen een eigen speld | De laatste melding |
| Meerdere meldingen van één inzet | Herkend als dezelfde inzet, dus één signaal | Losse meldingen |
| Voorlezen | Een zin met prioriteit, wat en waar | De tekst van de pager |
| Dashboardkaart, kaartbeeld en blueprints | Erbij | Zelf maken |

Je Home Assistant hoeft niet van buiten bereikbaar te zijn: hij opent zelf de verbinding. Je volgt tot tien kazernes en filters tegelijk.

> **Geen officiële alarmering.** Vertrouw voor een uitruk altijd op je pager.

## Installeren

1. Open de repository in HACS:

   [![Open de Birgir-repository in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=birger-nl&repository=birgir-homeassistant&category=integration)

   Of zelf: HACS → menu rechtsboven → **Aangepaste repositories** → `https://github.com/birger-nl/birgir-homeassistant`, type **Integratie**.
2. Installeer **Birgir P2000** en start Home Assistant opnieuw.
3. Voeg de integratie toe:

   [![Voeg de Birgir-integratie toe](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=birgir)

   Of zelf: **Instellingen → Apparaten en diensten → Integratie toevoegen → Birgir P2000**.
4. Je ziet een code. Open de link, controleer de code en tik op **Koppelen**. Je hebt een Birgir-account nodig: gratis en anoniem, zonder e-mail.
5. Kies bij Birgir **Kazerne volgen** of **Filter volgen**. Herhaal dat voor elke kazerne.

Home Assistant 2026.3 of nieuwer.

## Wat je krijgt

Per kazerne of filter een apparaat met:

| Entiteit | Wat |
|---|---|
| **Nieuwe melding** (event) | Het sein voor automatiseringen, met de prioriteit als soort |
| **Laatste melding** | Wat, waar, voertuigen, tijd en de link naar Birgir |
| **Kaart** | De kaart van de laatste melding, met de aanrijroute als die bekend is |
| **Inzet actief** | Aan tot tien minuten na een P1 of P2 |
| **Dagen zonder incident**, **inzetten per voertuig** | Alleen bij een kazerne |
| **Verbinding** | Of er meldingen binnen kunnen komen |
| **Proefmelding** (knop) | Zet in gang wat je aan **Nieuwe melding** hing, zodat je lampen en stem kunt proberen |

Testmeldingen worden niet getoond. Meldingen die je miste doordat de verbinding weg was, zie je alsnog, maar ze zetten niets in gang als ze ouder dan vijf minuten zijn.

Een proefmelding blijft in je eigen Home Assistant. Hij noemt zichzelf overal een proef, ook als hij wordt voorgelezen, en komt niet in de lijst, op de kaart of bij **Inzet actief**. De blueprints laten hem altijd door, welke prioriteit, soort of afstand je ook koos; de stille uren gelden wel.

## De dashboardkaart

Kies **Birgir** bij het toevoegen van een kaart. Een tik opent de melding in Birgir.

- **Laatste uitruk**: de kaart, wat, waar, hoe ver van huis en welke voertuigen.
- **Lijst**: de laatste inzetten.
- **Kazerne**: dagen zonder incident en de voertuigen. Bij een P1 of P2 wordt hij tien minuten lang het alarm.

Meerdere kazernes in één kaart kan ook.

![Kazernekaart tijdens een inzet](docs/alarm.png)

### Op de gewone kaart van Home Assistant

Elke inzet staat zeven dagen als speld op de kaart (instelbaar van 1 tot 30 dagen, bij de opties van de integratie):

```yaml
type: map
geo_location_sources:
  - source: birgir
    label_mode: icon
```

## Blueprints

| | |
|---|---|
| **Licht en stem bij een melding**: lampen meteen aan en daarna terug zoals ze stonden; voorlezen met de plek erbij, 's nachts stil, één keer per inzet | [Importeren](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fbirger-nl%2Fbirgir-homeassistant%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fbirgir%2Flicht_en_stem.yaml) |
| **Melding op je telefoon**: met kaart en een knop naar Birgir | [Importeren](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fbirger-nl%2Fbirgir-homeassistant%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fbirgir%2Ftelefoon.yaml) |

In beide kies je of alleen inzetten **dichtbij** meetellen (tot zoveel kilometer van huis) en welke **soorten inzet**. Bij licht en stem kan elke soort ook een eigen kleur krijgen.

Had je een blueprint al? Een update van de integratie neemt hem niet mee. Open **Instellingen → Automatiseringen en scènes → Blueprints**, en kies in het menu van de blueprint **Importeer blueprint opnieuw**. Je automatiseringen blijven staan.

## Zelf een automatisering maken

Gebruik **Nieuwe melding** als trigger. De plek komt vaak een paar seconden na de melding: dan wordt het attribuut `located` waar en staat de plek in `spoken`. De toestand verandert daarbij niet, dus je automatisering start één keer.

```yaml
triggers:
  - trigger: state
    entity_id: event.brandweerkazerne_klarenbeek_nieuwe_melding
    not_from: unavailable
    not_to: [unavailable, unknown]
conditions: "{{ trigger.to_state.attributes.priority in ['rea', 'high'] }}"
actions:
  - wait_template: "{{ state_attr(trigger.entity_id, 'located') }}"
    timeout: 8
  - action: tts.speak
    target:
      entity_id: tts.google_translate_nl_nl
    data:
      media_player_entity_id: media_player.woonkamer
      message: "{{ state_attr(trigger.entity_id, 'spoken') }}"
```

Handige attributen: `title`, `street`, `place`, `vehicles`, `priority` (`rea`, `high`, `med`, `low`), `service`, `url`, `image`, `first_of_incident`, `previous_priority`, `is_repositioning`, en:

| Attribuut | Wat |
|---|---|
| `distance_km` | Afstand tot huis in kilometers, in een rechte lijn. Leeg zolang de plek niet bekend is |
| `precise` | `false` als de plek een heel gebied is, zoals een dorp. De afstand is dan een schatting |
| `soort`, `soort_name` | Waar een brandweermelding over gaat: `brand`, `oms` (automatische melding), `stof`, `verkeer`, `water`, `storm`, `dier`, `hulp` of `ambu` |
| `is_test` | `true` bij een proefmelding |

## Privacy

Birgir bewaart dat er een Home Assistant aan je account hangt en wanneer die voor het laatst actief was, en telt hoeveel er zijn en met welke versie. Welke lampen of speakers je gebruikt en waar je woont, blijft bij jou: de afstand rekent je eigen Home Assistant uit. Ontkoppelen kan op [birgir.nl/instellingen/home-assistant](https://birgir.nl/instellingen/home-assistant).

## In English

Dutch emergency-services (P2000) calls for your fire station in Home Assistant, pushed over an open connection instead of polled. The integration and card are available in English; add this repository to HACS as an integration.
