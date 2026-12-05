# Weekly Insight Agent

[![Weekly insight report](https://github.com/comastomas/ga4-weekly-insight-agent/actions/workflows/weekly-report.yml/badge.svg)](https://github.com/comastomas/ga4-weekly-insight-agent/actions/workflows/weekly-report.yml)

> **Dec 2026:** zdroje dat su teraz zamenitelne - Google Search Console,
> Cloudflare Web Analytics (bez cookies), Cloudflare Analytics Engine (kliky
> na `/go/<id>`) a volitelne GA4. Spustenie: `python weekly_insight_agent.py`
> (`--no-email` pre test). Model LLM sa da zmenit cez `ANTHROPIC_MODEL`.

Tyzdenny report pre poplatkomer.sk (a buducich SMB klientov): GA4 data ->
Python vypocty -> Claude API narativ + jedno konkretne odporucanie.

Toto je hlavny freelance portfolio kus — "sellable skill" nie je extrakcia
dat (to robi GA4 natívne aj Looker Studio), ale AI-generovany zrozumitelny
zhrnujuci text s konkretnym odporucanim, doruceny automaticky.

## Architektura

```
GA4 Data API --> Python (vypocty, deterministicke) --> Claude API (narativ) --> Email (SMTP)
```

Prisna deelba: Python pocita VSETKY cisla (tyzden-na-tyzden zmeny). Claude
dostane len uz hotove predpocitane hodnoty, nikdy surove GA4 data — takze
nemoze vymysliet cislo, ktore v datach nie je. Toto je zamerna architekturna
volba zdokumentovana v pamati projektu, nie nahoda.

`ClientProfile` (v `ga4_weekly_insight_agent.py`) parametrizuje vsetko, co sa
lisi medzi klientmi — GA4 property, jazyk, aka udalost je "konverzia", biznis
kontext pre LLM prompt. Pridat noveho SMB klienta = pridat novy
`ClientProfile`, nie prepisovat logiku.

## Zavislosti na predchadzajucom kroku

Pouziva rovnaky service account a GA4 property ako `../ga4-verification/`.
Ak uz mas `service-account-key.json` odtial, skopiruj/presun ho sem (alebo
priprav novy, ak chces oddeleny kluc pre tento skript).

## Setup

```bash
cd ga4-weekly-insight-agent
pip install -r requirements.txt
cp .env.example .env
# vyplnit GA4_PROPERTY_ID, GOOGLE_APPLICATION_CREDENTIALS
# ANTHROPIC_API_KEY je volitelny — bez neho skript vypise len vypocitane
# cisla (Python vrstva), LLM cast preskoci s jasnou spravou preco
python ga4_weekly_insight_agent.py
```

## Anthropic API kľúč (ak ho este nemas)

Toto NIE JE to iste co predplatne Claude.ai/Claude Code — API kluc je
samostatny ucet s vlastnym platenim za token, zalozeny na
console.anthropic.com (Settings -> API Keys -> Create Key). Bez neho skript
funguje, len vynecha poslednu vrstvu (narativ).

## Email delivery (SMTP)

Volitelne, rovnaky graceful-skip vzor ako pri Anthropic kluci — bez SMTP
premennych v `.env` skript report len vypise do konzoly.

1. `myaccount.google.com/apppasswords` -> vygeneruj App Password (vyzaduje
   zapnute 2-faktorove overenie na danom Google ucte). Nepouzivaj bezne
   heslo do Gmailu.
2. Doplnit do `.env`: `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`,
   `REPORT_RECIPIENT_EMAIL` (viac adries oddelenych ciarkou) — vid
   `.env.example`.
3. Spustit skript — na konci vypisu bude bud `[Email odoslany na: ...]`
   alebo jasna chybova sprava (spravne heslo/host/port).

Nie je to viazane na Gmail — kazdy SMTP provider (vlastna domena, SendGrid,
Mailgun v SMTP rezime...) funguje rovnako, len sa zmenia `SMTP_HOST`/`SMTP_PORT`.

## Automaticky tyzdenny beh (GitHub Actions)

Skript sa da spustit manualne, ale realny "AI agent, ktory pracuje za teba"
argument potrebuje bezobsluzny, spolahlivy rozvrh — nie zavisly od toho, ci
je notebook zapnuty. `.github/workflows/weekly-report.yml` je hotovy: bezi
kazdy pondelok rano (cron) + da sa spustit aj rucne (`workflow_dispatch`,
tlacidlo "Run workflow" v GitHub Actions tabe — dobre na testovanie).

Setup (raz):

1. Push tohto priecinka do (verejneho alebo privatneho) GitHub repozitara.
2. V repe: **Settings -> Secrets and variables -> Actions -> New repository
   secret** — pridat kazdy z tychto:
   - `GA4_PROPERTY_ID`
   - `GOOGLE_SERVICE_ACCOUNT_JSON` — cely obsah `service-account-key.json`
     (skopirovat cely JSON ako text, nie cestu k suboru)
   - `ANTHROPIC_API_KEY`
   - `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`,
     `REPORT_RECIPIENT_EMAIL`, `SMTP_FROM_NAME` (posledny volitelny)
3. **Actions** tab -> "Weekly GA4 insight report" -> **Run workflow** (rucne
   spustenie) -> over, ze prislo email a beh v logu skoncil bez chyby.
4. Od tohto momentu bezi sam kazdy pondelok, bez toho, aby si co i len
   otvoril notebook.

`service-account-key.json` aj `.env` su v `.gitignore` — nikdy sa
nedostanu do repozitara, aj keby bol verejny. Secrets v GitHub Actions su
zasifrovane a nevidno ich v logoch.

## Stav — co je hotove a co chyba

- [x] GA4 fetch vrstva (aktivni pouzivatelia, sessions, engagement rate,
      pageviews, top 3 kanaly)
- [x] Tyzden-na-tyzden porovnanie (Python, deterministicke, `%` zmeny)
- [x] LLM narativ vrstva (Claude API, strukturovany prompt, len predpocitane
      cisla)
- [x] Gracefully zvladnute obdobie bez dat (0 aktivnych pouzivatelov —
      nehadza chybu, len to tak aj vypise/narátuje)
- [ ] `conversion_event_name` v `ClientProfile` — zatial `None`, kym
      poplatkomer.sk nema nastaveny custom GA4 event pre "konverziu"
      (napr. dokoncenie kalkulacky). Ked bude, staci doplnit jeden riadok.
- [x] Delivery vrstva — email cez SMTP (graceful skip bez konfiguracie),
      pripravene aj pre Slack, ak si to niektory klient vyzida
- [x] Automaticky tyzdenny beh v cloude (GitHub Actions, `workflow_dispatch`
      pre manualny test) — nezavisly od notebooku
- [ ] Realne (nie takmer nulove) data — vyzaduje bud lokalny dev tracking
      (viď `../ga4-verification/README.md`, ADR-009) alebo rozhodnutie o
      produkcnom trackingu

## Spustenie s dnesnymi (skoro nulovymi) datami

Kym poplatkomer.sk nema produkcny tracking, skript beh dokonci a vypise
korektne nuly/`n/a` namiesto pádu — to je zamerne otestovane sprava, nie
chyba. Pre nenulove cisla pouzi rovnaky trik ako pri verifikacii: spusti
`npm run dev` v `investicny-porovnavac`, precklikaj par stranok viackrat pocas
niekolkych dni, a report zacne mat co ukazat.
