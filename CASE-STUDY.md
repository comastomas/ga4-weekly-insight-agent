# Prípadová štúdia: Týždenný GA4 Insight Agent

**Automatizovaný reporting s AI naratívom — navrhnuté, postavené a nasadené pre poplatkomer.sk**

*Tomáš Galan — AI-augmented builder | [github.com/comastomas/ga4-weekly-insight-agent](https://github.com/comastomas/ga4-weekly-insight-agent)*

---

## Problém

Väčšina malých a stredných firiem má Google Analytics nastavený, ale nikto si ho pravidelne nepozerá. Nie je to nedostatok záujmu — je to nedostatok času a chuti interpretovať grafy a percentá každý týždeň. Výsledok: dáta existujú, ale nikto z nich nerobí rozhodnutia.

Google Analytics ani Looker Studio tento problém neriešia. Ukážu čísla — ale interpretáciu a odporúčanie, čo s nimi urobiť, musí spraviť človek. A to je presne krok, ktorý sa v praxi väčšinou vynechá.

## Riešenie

Agent beží raz týždenne, sám, a robí tri veci v prísne oddelenom poradí:

```
GA4 Data API  →  Python (deterministické výpočty)  →  Claude API (naratív)  →  Email
```

1. **GA4 Data API** stiahne skutočné dáta za posledný ukončený týždeň — aktívnych používateľov, relácie, mieru zapojenia, zobrazenia stránok, top zdroje návštevnosti.
2. **Python** vypočíta všetky čísla — medzitýždňové zmeny v percentách, porovnanie s predchádzajúcim obdobím. Toto je zámerná architektonická voľba: čísla nikdy nepočíta AI.
3. **Claude API** dostane už hotové, overené čísla — nikdy surové dáta — a napíše z nich 2-3 vety zrozumiteľného zhrnutia a presne jedno konkrétne, akčné odporúčanie na ďalší týždeň.
4. **Email** s hotovým reportom príde automaticky, bez toho, aby sa niekto kamkoľvek prihlasoval.

Táto deľba zodpovednosti (Python počíta, AI len opisuje) nie je detail — je to hlavný dôvod, prečo sa dá takémuto reportu dôverovať. AI nemá šancu vymyslieť číslo, ktoré v dátach nie je.

## Ako to vyzerá v praxi

Príklad skutočného výstupu z behu proti poplatkomer.sk (nízka návštevnosť, keďže ide zatiaľ o testovacie dáta z vývojového prostredia — mechanika je ale identická s produkčnou prevádzkou):

> *"Tento týždeň navštívilo web 2 aktívnych používateľov s 3 reláciami. Vzhľadom na nedostatok porovnateľných dát z predchádzajúceho týždňa nie je možné určiť trend. Odporúčanie: zdieľajte odkaz na kalkulačku poplatkov v relevantných online komunitách zameraných na investovanie, aby ste získali prvú merateľnú návštevnosť na porovnanie."*

Krátke, konkrétne, bez žargónu — presne to, čo si majiteľ firmy prečíta za 15 sekúnd v telefóne.

## Dôkaz, nie sľub

Toto nie je koncept na papieri. Tri veci sú overiteľné priamo:

- **Kód je verejný** — [github.com/comastomas/ga4-weekly-insight-agent](https://github.com/comastomas/ga4-weekly-insight-agent), vrátane histórie commitov.
- **Automatizácia beží v cloude** — na GitHub Actions, každý pondelok, nezávisle od akéhokoľvek notebooku. Status odznak v README ukazuje živý stav posledného behu.
- **End-to-end funkčnosť je potvrdená** — reálne pripojenie na Google Analytics 4 property poplatkomer.sk cez service account s Viewer prístupom, reálny beh Claude API, reálne doručený email.

## Náklady prevádzky

| Položka | Hodnota |
|---|---|
| Cena Claude API (Sonnet) | $2 / $10 za milión tokenov |
| Jeden týždenný report (≈ 800 tokenov) | ≈ $0.004 |
| **Za rok, jeden klient (52 reportov)** | **≈ $0.20** |

Infraštruktúra (GitHub Actions) je v rámci bezplatného limitu. Jediný reálny náklad je token spotreba Claude API — rádovo centy ročne na klienta.

## Bezpečnosť dát

Prístupový účet (Google service account) má výhradne Viewer oprávnenie na úrovni GA4 property — nemôže nič meniť ani mazať, len čítať agregované metriky. Klient zostáva vlastníkom svojho Google Analytics účtu po celý čas.

## Prečo je to škálovateľné

Každý klient má vlastný `ClientProfile` — jeden malý konfiguračný objekt, ktorý definuje GA4 property, jazyk, čo sa u neho počíta ako "konverzia" a krátky biznis kontext pre AI naratív. Pridanie nového klienta znamená pridať nový profil, nie prepisovať logiku. Rovnaký kód, ktorý dnes reportuje poplatkomer.sk, vie zajtra rovnako spoľahlivo reportovať e-shopu, službám alebo lokálnej firme.

## O autorovi

Tomáš Galan je nezávislý freelancer zameraný na dátovú analytiku a automatizáciu pre malé a stredné firmy v SK/CZ regióne. Pracuje ako AI-augmented builder — s AI nástrojmi ako prirodzenou súčasťou práce, nie ako náhradou za pochopenie toho, čo sa reálne stavia. Táto prípadová štúdia je prvý verejný dôkaz tohto prístupu: od nápadu po funkčnú, automatizovanú, overiteľnú produkciu.

---

*Kontakt: galantomi@gmail.com*
