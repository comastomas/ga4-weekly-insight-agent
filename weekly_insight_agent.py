"""
Weekly Insight Agent - tyzdenny report z dat, ktore klient realne ma.

Architektura (zamerne prisna deelba zodpovednosti, aby LLM nikdy nehalucinoval
cisla):

    Zdroje dat  -->  Python (vypocty, deterministicke)  -->  Claude API (narativ)  -->  Email

Zdroje su volitelne a nezavisle - kazdy sa zapne len ak ma nastavene premenne
prostredia, inak sa v reporte jasne uvedie, ze chyba (nikdy sa netvari ako 0):

  * Google Search Console  - co ludia hladaju, zobrazenia, kliky, pozicia
  * Cloudflare Web Analytics - navstevy a zobrazenia stranok (bez cookies)
  * Cloudflare Analytics Engine - kliky na affiliate/CTA presmerovania (/go/<id>)
  * GA4 (povodny zdroj)      - pre klientov, ktori GA4 maju spravne nasadene

Python vypocita VSETKY cisla (tyzden-na-tyzden zmeny, %). Claude dostane len
hotove hodnoty a napise 2-3 vety + JEDNO konkretne odporucanie.

`ClientProfile` parametrizuje rozdiely medzi klientmi. Pridat klienta =
pridat ClientProfile, nie prepisovat logiku.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable, Optional

from dotenv import load_dotenv

load_dotenv()


# ---------------------------------------------------------------------------
# 1) ClientProfile - co sa meni medzi klientmi
# ---------------------------------------------------------------------------


@dataclass
class ClientProfile:
    business_name: str
    language: str = "sk"
    business_context: str = ""
    # Google Search Console property, napr. "sc-domain:poplatkomer.sk".
    gsc_site_url: str = ""
    # Cloudflare Web Analytics site tag (ID stranky vo Web Analytics).
    cf_web_analytics_site_tag: str = ""
    # Analytics Engine dataset s klikmi na /go/<id> (blob1=ciel, blob2=zdrojova stranka).
    cf_clicks_dataset: str = ""
    # Zdrojove stranky, ktore su testovacie a do reportu nepatria.
    clicks_excluded_sources: tuple[str, ...] = ()
    ga4_property_id: str = ""


POPLATKOMER = ClientProfile(
    business_name="Poplatkomer.sk",
    business_context=(
        "Nezavisly porovnavac poplatkov investicnych platforiem pre slovensky "
        "trh, monetizovany cez affiliate. Lievik: vyhladavanie Google -> "
        "navsteva -> klik na 'Zalozit ucet' (/go/<platforma>) -> registracia "
        "u brokera. Web je novy (od aug 2026), hlavny problem je nizka "
        "navstevnost. Nedavaj investicne odporucania."
    ),
    gsc_site_url=os.environ.get("GSC_SITE_URL", "sc-domain:poplatkomer.sk"),
    cf_web_analytics_site_tag=os.environ.get("CF_WEB_ANALYTICS_SITE_TAG") or "cd4e22f4409446538867e37c9b1fc119",
    cf_clicks_dataset=os.environ.get("CF_CLICKS_DATASET", "poplatkomer_clicks"),
    clicks_excluded_sources=("/claude-test", "/test-claude"),
    # Poplatkomer GA4 zamerne nema (ADR-009, bez cookies) - GA4 property by
    # vracala len nuly, ktore by posobili ako meranie.
    ga4_property_id="",
)


# ---------------------------------------------------------------------------
# 2) Datovy model - zdroj vrati "Section" za dve obdobia
# ---------------------------------------------------------------------------


@dataclass
class Metric:
    label: str
    current: float
    previous: float
    kind: str = "int"  # int | pct (0-1) | float1

    @property
    def change_pct(self) -> Optional[float]:
        return pct_change(self.current, self.previous)

    def fmt(self, value: float) -> str:
        if self.kind == "pct":
            return f"{value:.1%}"
        if self.kind == "float1":
            return f"{value:.1f}"
        return str(int(round(value)))


@dataclass
class Section:
    title: str
    metrics: list[Metric] = field(default_factory=list)
    # Top zoznamy za aktualny tyzden: nazov -> [(polozka, hodnota)]
    tops: dict[str, list[tuple[str, int]]] = field(default_factory=dict)
    note: str = ""  # napr. preco zdroj chyba


@dataclass
class Period:
    start: date
    end: date


def pct_change(current: float, previous: float) -> Optional[float]:
    """None namiesto delenia nulou - LLM dostane instrukciu to vynechat."""
    if previous == 0:
        return None
    return round((current - previous) / previous * 100, 1)


def _fmt_change(value: Optional[float]) -> str:
    if value is None:
        return "n/a"
    sign = "+" if value >= 0 else ""
    return f"{sign}{value}%"


# ---------------------------------------------------------------------------
# 3) Zdroje - len fetch dat, ziadna interpretacia
# ---------------------------------------------------------------------------


def _google_credentials(scopes: list[str]):
    from google.oauth2 import service_account

    path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "")
    if not path or not os.path.exists(path):
        raise RuntimeError("GOOGLE_APPLICATION_CREDENTIALS neukazuje na JSON kluc service accountu")
    return service_account.Credentials.from_service_account_file(path, scopes=scopes)


def source_search_console(profile: ClientProfile, cur: Period, prev: Period) -> Section:
    from googleapiclient.discovery import build

    creds = _google_credentials(["https://www.googleapis.com/auth/webmasters.readonly"])
    svc = build("searchconsole", "v1", credentials=creds, cache_discovery=False)

    def query(period: Period, dims: list[str], limit: int = 10) -> list[dict]:
        body = {
            "startDate": str(period.start),
            "endDate": str(period.end),
            "dimensions": dims,
            "rowLimit": limit,
            "dataState": "all",
        }
        return svc.searchanalytics().query(siteUrl=profile.gsc_site_url, body=body).execute().get("rows", [])

    def totals(period: Period) -> dict:
        rows = query(period, [], 1)
        return rows[0] if rows else {"clicks": 0, "impressions": 0, "ctr": 0, "position": 0}

    t_cur, t_prev = totals(cur), totals(prev)
    top_queries = query(cur, ["query"], 10)
    top_pages = query(cur, ["page"], 25)
    # "Prilezitosti": dopyty s poziciou 5-20 a aspon nejakymi zobrazeniami -
    # najlacnejsi rast (posun na prvu stranu / top 3).
    opportunities = sorted(
        (r for r in query(cur, ["query"], 100) if 5 <= r.get("position", 0) <= 20),
        key=lambda r: -r.get("impressions", 0),
    )[:5]

    return Section(
        title="Google vyhladavanie (Search Console)",
        metrics=[
            Metric("Zobrazenia vo vysledkoch", t_cur.get("impressions", 0), t_prev.get("impressions", 0)),
            Metric("Kliky z Googlu", t_cur.get("clicks", 0), t_prev.get("clicks", 0)),
            Metric("CTR", t_cur.get("ctr", 0), t_prev.get("ctr", 0), "pct"),
            Metric("Priemerna pozicia (nizsie = lepsie)", t_cur.get("position", 0), t_prev.get("position", 0), "float1"),
        ],
        tops={
            "Top dopyty (zobrazenia)": sorted(
                ((r["keys"][0], int(r.get("impressions", 0))) for r in top_queries), key=lambda x: -x[1]
            )[:5],
            "Top stranky (zobrazenia)": sorted(
                ((r["keys"][0].replace("https://poplatkomer.sk", "") or "/", int(r.get("impressions", 0))) for r in top_pages),
                key=lambda x: -x[1],
            )[:5],
            "Prilezitosti - pozicia 5-20 (dopyt, zobrazenia)": [
                (f"{r['keys'][0]} (poz. {r.get('position', 0):.0f})", int(r.get("impressions", 0))) for r in opportunities
            ],
        },
    )


def _cf_request(url: str, payload: bytes, content_type: str) -> dict | str:
    token = os.environ.get("CF_API_TOKEN", "")
    if not token:
        raise RuntimeError("CF_API_TOKEN nie je nastaveny")
    req = urllib.request.Request(
        url, data=payload, headers={"Authorization": f"Bearer {token}", "Content-Type": content_type}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read().decode("utf-8")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _cf_account_id() -> str:
    acc = os.environ.get("CF_ACCOUNT_ID", "")
    if not acc:
        raise RuntimeError("CF_ACCOUNT_ID nie je nastaveny")
    return acc


def source_cloudflare_web_analytics(profile: ClientProfile, cur: Period, prev: Period) -> Section:
    if not profile.cf_web_analytics_site_tag:
        raise RuntimeError("CF_WEB_ANALYTICS_SITE_TAG nie je nastaveny")
    acc = _cf_account_id()
    gql = """
    query($acc: String!, $tag: String!, $from: Date!, $to: Date!) {
      viewer { accounts(filter: {accountTag: $acc}) {
        totals: rumPageloadEventsAdaptiveGroups(limit: 1, filter: {siteTag: $tag, date_geq: $from, date_leq: $to}) {
          count sum { visits }
        }
        pages: rumPageloadEventsAdaptiveGroups(limit: 5, orderBy: [count_DESC], filter: {siteTag: $tag, date_geq: $from, date_leq: $to}) {
          count dimensions { requestPath }
        }
        refs: rumPageloadEventsAdaptiveGroups(limit: 5, orderBy: [sum_visits_DESC], filter: {siteTag: $tag, date_geq: $from, date_leq: $to}) {
          sum { visits } dimensions { refererHost }
        }
      } }
    }"""

    def run(period: Period) -> dict:
        body = json.dumps(
            {"query": gql, "variables": {"acc": acc, "tag": profile.cf_web_analytics_site_tag,
                                         "from": str(period.start), "to": str(period.end)}}
        ).encode()
        res = _cf_request("https://api.cloudflare.com/client/v4/graphql", body, "application/json")
        if not isinstance(res, dict) or res.get("errors"):
            raise RuntimeError(f"Cloudflare GraphQL chyba: {res.get('errors') if isinstance(res, dict) else res}")
        return res["data"]["viewer"]["accounts"][0]

    a_cur, a_prev = run(cur), run(prev)

    def tot(a: dict) -> tuple[int, int]:
        t = a["totals"][0] if a["totals"] else {"count": 0, "sum": {"visits": 0}}
        return int(t["sum"]["visits"]), int(t["count"])

    v_cur, pv_cur = tot(a_cur)
    v_prev, pv_prev = tot(a_prev)
    return Section(
        title="Navstevnost (Cloudflare Web Analytics, bez cookies)",
        metrics=[
            Metric("Navstevy", v_cur, v_prev),
            Metric("Zobrazenia stranok", pv_cur, pv_prev),
        ],
        tops={
            "Top stranky (zobrazenia)": [(p["dimensions"]["requestPath"], int(p["count"])) for p in a_cur["pages"]],
            "Odkial prisli (navstevy)": [
                (r["dimensions"]["refererHost"] or "(priamo)", int(r["sum"]["visits"])) for r in a_cur["refs"]
            ],
        },
    )


def source_cloudflare_clicks(profile: ClientProfile, cur: Period, prev: Period) -> Section:
    acc = _cf_account_id()
    ds = profile.cf_clicks_dataset
    excluded = ", ".join("'" + s.replace("'", "") + "'" for s in profile.clicks_excluded_sources) or "''"

    def sql(q: str) -> list[dict]:
        res = _cf_request(
            f"https://api.cloudflare.com/client/v4/accounts/{acc}/analytics_engine/sql", q.encode(), "text/plain"
        )
        if not isinstance(res, dict) or "data" not in res:
            raise RuntimeError(f"Analytics Engine SQL chyba: {res}")
        return res["data"]

    def where(p: Period) -> str:
        # Koniec obdobia vratane -> < nasledujuci den.
        return (f"timestamp >= toDateTime('{p.start} 00:00:00') AND "
                f"timestamp < toDateTime('{p.end + timedelta(days=1)} 00:00:00') AND blob2 NOT IN ({excluded})")

    def total(p: Period) -> int:
        rows = sql(f"SELECT SUM(_sample_interval) AS n FROM {ds} WHERE {where(p)}")
        return int(float(rows[0]["n"] or 0)) if rows else 0

    by_target = sql(
        f"SELECT blob1 AS t, SUM(_sample_interval) AS n FROM {ds} WHERE {where(cur)} GROUP BY t ORDER BY n DESC LIMIT 10"
    )
    by_page = sql(
        f"SELECT blob2 AS s, SUM(_sample_interval) AS n FROM {ds} WHERE {where(cur)} GROUP BY s ORDER BY n DESC LIMIT 5"
    )
    return Section(
        title="Kliky na affiliate / 'Zalozit ucet' (/go/)",
        metrics=[Metric("Kliky spolu", total(cur), total(prev))],
        tops={
            "Podla platformy": [(r["t"], int(float(r["n"]))) for r in by_target],
            "Z ktorej stranky": [(r["s"], int(float(r["n"]))) for r in by_page],
        },
    )


def source_ga4(profile: ClientProfile, cur: Period, prev: Period) -> Section:
    if not profile.ga4_property_id:
        raise RuntimeError("GA4_PROPERTY_ID nie je nastavene")
    from google.analytics.data_v1beta import BetaAnalyticsDataClient
    from google.analytics.data_v1beta.types import DateRange, Metric as GaMetric, RunReportRequest

    client = BetaAnalyticsDataClient(
        credentials=_google_credentials(["https://www.googleapis.com/auth/analytics.readonly"])
    )
    names = ["activeUsers", "sessions", "engagementRate"]

    def run(p: Period) -> dict:
        resp = client.run_report(RunReportRequest(
            property=f"properties/{profile.ga4_property_id}",
            date_ranges=[DateRange(start_date=str(p.start), end_date=str(p.end))],
            metrics=[GaMetric(name=n) for n in names],
        ))
        if not resp.rows:
            return {n: 0.0 for n in names}
        return {names[i]: float(resp.rows[0].metric_values[i].value) for i in range(len(names))}

    c, p = run(cur), run(prev)
    return Section(
        title="GA4",
        metrics=[
            Metric("Aktivni pouzivatelia", c["activeUsers"], p["activeUsers"]),
            Metric("Relacie", c["sessions"], p["sessions"]),
            Metric("Engagement rate", c["engagementRate"], p["engagementRate"], "pct"),
        ],
    )


SOURCES: list[tuple[str, Callable[[ClientProfile, Period, Period], Section], Callable[[ClientProfile], bool]]] = [
    ("Search Console", source_search_console, lambda pr: bool(pr.gsc_site_url)),
    ("Web Analytics", source_cloudflare_web_analytics, lambda pr: bool(pr.cf_web_analytics_site_tag)),
    ("Affiliate kliky", source_cloudflare_clicks, lambda pr: bool(pr.cf_clicks_dataset)),
    ("GA4", source_ga4, lambda pr: bool(pr.ga4_property_id)),
]


def collect(profile: ClientProfile, cur: Period, prev: Period) -> list[Section]:
    sections: list[Section] = []
    for name, fn, enabled in SOURCES:
        if not enabled(profile):
            continue
        try:
            sections.append(fn(profile, cur, prev))
        except Exception as exc:  # jeden zdroj nesmie zhodit cely report
            sections.append(Section(title=name, note=f"ZDROJ NEDOSTUPNY: {exc}"))
    return sections


# ---------------------------------------------------------------------------
# 4) Textova reprezentacia - rovnaka pre LLM aj email
# ---------------------------------------------------------------------------


def render_sections(sections: list[Section]) -> str:
    out: list[str] = []
    for s in sections:
        out.append(f"## {s.title}")
        if s.note:
            out.append(f"  {s.note}")
            continue
        for m in s.metrics:
            out.append(f"  {m.label}: {m.fmt(m.current)} (minuly tyzden {m.fmt(m.previous)}, zmena {_fmt_change(m.change_pct)})")
        for name, items in s.tops.items():
            if items:
                out.append(f"  {name}: " + "; ".join(f"{k} = {v}" for k, v in items))
            else:
                out.append(f"  {name}: (ziadne data)")
    return "\n".join(out)


def build_narrative_prompt(profile: ClientProfile, cur: Period, prev: Period, sections: list[Section]) -> str:
    return "\n".join([
        f"Biznis: {profile.business_name}",
        f"Kontext: {profile.business_context}",
        f"Obdobie: {cur.start} az {cur.end} (predchadzajuci tyzden: {prev.start} az {prev.end})",
        "",
        "PREDPOCITANE METRIKY (hotove cisla, nic nepocitaj sam):",
        render_sections(sections),
        "",
        "ULOHA: Napis 2-3 vety zhrnutia v beznom jazyku a presne JEDNO konkretne, "
        "akcne odporucanie na dalsi tyzden, ktore sa opiera o konkretny riadok "
        "vyssie (napr. dopyt v 'Prilezitosti' alebo stranku s klikmi). Pouzivaj "
        "IBA cisla uvedene vyssie. Pri zmene 'n/a' percenta nespominaj. Ak je zdroj "
        "NEDOSTUPNY, povedz to jednou vetou a necitaj ho ako nulu. Pri malych cislach "
        "(jednotky) neinterpretuj percentualne zmeny ako trend. "
        f"Pis v jazyku: {profile.language}.",
    ])


def generate_narrative(prompt: str) -> str:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return "[LLM narativ preskoceny - ANTHROPIC_API_KEY nie je nastaveny. Cisla nizsie su platne.]"
    import anthropic

    # Model v premennej, aby vyradenie modelu nevyzadovalo zmenu kodu
    # (claude-sonnet-4-5 bol vyradeny 30. 11. 2026 a report by padol).
    model = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5")
    try:
        response = anthropic.Anthropic(api_key=api_key).messages.create(
            model=model, max_tokens=4000, messages=[{"role": "user", "content": prompt}]
        )
        texts = [b.text for b in response.content if getattr(b, "type", "") == "text"]
        text = "\n".join(texts).strip() or "[LLM nevratil text.]"
        if getattr(response, "stop_reason", "") == "max_tokens":
            text += "\n[Narativ bol skrateny limitom tokenov.]"
        return text
    except Exception as exc:  # report s cislami ma odist aj bez narativu
        return f"[LLM narativ zlyhal ({model}): {exc}. Cisla nizsie su platne.]"


# ---------------------------------------------------------------------------
# 5) Delivery - email (SMTP)
# ---------------------------------------------------------------------------


def _smtp_config_from_env() -> Optional[dict]:
    host, user = os.environ.get("SMTP_HOST"), os.environ.get("SMTP_USER")
    password, recipients = os.environ.get("SMTP_PASSWORD"), os.environ.get("REPORT_RECIPIENT_EMAIL")
    if not all([host, user, password, recipients]):
        return None
    return {
        "host": host,
        "port": int(os.environ.get("SMTP_PORT", "587")),
        "user": user,
        "password": password,
        "recipients": [r.strip() for r in recipients.split(",") if r.strip()],
        "from_name": os.environ.get("SMTP_FROM_NAME", "Weekly Insight Agent"),
    }


def build_email_body(profile: ClientProfile, cur: Period, sections: list[Section], narrative: str) -> str:
    return "\n".join([
        f"Tyzdenny report - {profile.business_name}",
        f"Obdobie: {cur.start} az {cur.end}",
        "",
        narrative.strip(),
        "",
        "-" * 40,
        "Podrobne cisla (Python, deterministicke):",
        render_sections(sections),
        "",
        "-" * 40,
        "Automaticky vygenerovane - Weekly Insight Agent.",
    ])


def send_email_report(profile: ClientProfile, cur: Period, body: str) -> bool:
    config = _smtp_config_from_env()
    if config is None:
        print("\n[Email preskoceny - SMTP premenne nie su vsetky nastavene.]")
        return False
    import smtplib
    from email.mime.text import MIMEText

    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = f"Tyzdenny report - {profile.business_name} ({cur.start} - {cur.end})"
    msg["From"] = f"{config['from_name']} <{config['user']}>"
    msg["To"] = ", ".join(config["recipients"])
    try:
        with smtplib.SMTP(config["host"], config["port"]) as server:
            server.starttls()
            server.login(config["user"], config["password"])
            server.sendmail(config["user"], config["recipients"], msg.as_string())
        print(f"\n[Email odoslany na: {', '.join(config['recipients'])}]")
        return True
    except Exception as exc:
        print(f"\n[Chyba pri odosielani emailu: {exc}]")
        return False


# ---------------------------------------------------------------------------
# 6) Orchestracia
# ---------------------------------------------------------------------------


def report_periods(today: date) -> tuple[Period, Period]:
    """Posledny kompletny tyzden konciaci predvcerom (GSC ma 2-3 dni oneskorenie,
    rovnaky koniec pre vsetky zdroje = porovnatelne cisla) a tyzden pred nim."""
    end = today - timedelta(days=2)
    cur = Period(end - timedelta(days=6), end)
    prev = Period(cur.start - timedelta(days=7), cur.start - timedelta(days=1))
    return cur, prev


def run_weekly_report(profile: ClientProfile, send: bool = True) -> None:
    cur, prev = report_periods(date.today())
    print(f"Report za {profile.business_name}: {cur.start} - {cur.end}")
    sections = collect(profile, cur, prev)
    print("\n=== Predpocitane metriky ===")
    print(render_sections(sections))
    narrative = generate_narrative(build_narrative_prompt(profile, cur, prev, sections))
    print("\n=== Narativ ===")
    print(narrative)
    if send:
        send_email_report(profile, cur, build_email_body(profile, cur, sections, narrative))


if __name__ == "__main__":
    run_weekly_report(POPLATKOMER, send="--no-email" not in sys.argv)
