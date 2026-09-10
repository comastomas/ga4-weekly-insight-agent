"""
GA4 Weekly Insight Agent.

Architektura (zamerne prisna deelba zodpovednosti, aby LLM nikdy nehalucinoval
cisla):

    GA4 Data API  -->  Python (vypocty, deterministicke)  -->  Claude API (naratil)  -->  Email

Python vypocita VSETKY cisla (tyzden-na-tyzden zmeny, %). Claude dostane len
uz hotove, predpocitane hodnoty a napise z nich 2-3 vety + JEDNO konkretne
odporucanie. Claude nikdy nedostane surove GA4 data ani nepocita nic sam -
tym padom nemoze vymysliet cislo, ktore v datach nie je. Hotovy report sa
posle emailom - to je cast, ktoru GA4 ani Looker Studio neponuka natívne.

`ClientProfile` parametrizuje rozdiely medzi poplatkomer.sk a buducimi SMB
klientmi (property ID, nazov biznisu, jazyk, ake udalosti su "konverzia").

Pouzitie:
    pip install -r requirements.txt
    cp .env.example .env   # GA4_PROPERTY_ID, GOOGLE_APPLICATION_CREDENTIALS,
                            # ANTHROPIC_API_KEY, SMTP_* (vsetko okrem GA4
                            # je volitelne - bez toho skript len vypise
                            # menej vysledkov do konzoly, nespadne)
    python ga4_weekly_insight_agent.py
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

from dotenv import load_dotenv
from google.analytics.data_v1beta import BetaAnalyticsDataClient
from google.analytics.data_v1beta.types import (
    DateRange,
    Dimension,
    Metric,
    RunReportRequest,
)
from google.oauth2 import service_account

load_dotenv()


# ---------------------------------------------------------------------------
# 1) ClientProfile - co sa meni medzi klientmi
# ---------------------------------------------------------------------------


@dataclass
class ClientProfile:
    """Parametrizuje jedneho klienta - poplatkomer.sk dnes, buduci SMB klient
    zajtra. Nic klient-specificke by nemalo byt natvrdo v kode nizsie."""

    business_name: str
    ga4_property_id: str
    language: str = "sk"
    timezone: str = "Europe/Bratislava"
    # Nazov custom GA4 udalosti, ktora predstavuje "konverziu" pre tohto
    # klienta (napr. odoslanie formulara, dokoncenie kalkulacky). None, ak
    # este ziadna nie je nastavena - vtedy sa konverzie v reporte vynechaju
    # namiesto toho, aby sa vypisovala nula, ktora by posobila ako meranie.
    conversion_event_name: Optional[str] = None
    # Kratky kontext pre LLM o biznise, aby odporucanie davalo zmysel
    # (nie vseobecna fraza, ale konkretne pre tento typ webu).
    business_context: str = ""


POPLATKOMER = ClientProfile(
    business_name="Poplatkomer.sk",
    ga4_property_id=os.environ.get("GA4_PROPERTY_ID", ""),
    conversion_event_name=None,  # TODO: nastavit po pridani GA4 event trackingu
    business_context=(
        "Afiliovany porovnavac poplatkov investicnych platforiem. Hlavny "
        "biznis ciel je organicka navstevnost a preklik na afiliovany "
        "odkaz brokera cez kalkulacku poplatkov."
    ),
)


# ---------------------------------------------------------------------------
# 2) GA4 vrstva - len fetchovanie dat, ziadna interpretacia
# ---------------------------------------------------------------------------


@dataclass
class WeeklyMetrics:
    """Surove, uz z GA4 vytiahnute cisla za jedno 7-dnove obdobie."""

    start_date: date
    end_date: date
    active_users: int = 0
    sessions: int = 0
    engaged_sessions: int = 0
    engagement_rate: float = 0.0
    screen_page_views: int = 0
    conversions: Optional[int] = None
    top_channels: list[tuple[str, int]] = field(default_factory=list)


def _get_client(credentials_path: str) -> BetaAnalyticsDataClient:
    if not credentials_path or not os.path.exists(credentials_path):
        sys.exit(
            "Chyba: GOOGLE_APPLICATION_CREDENTIALS v .env neukazuje na "
            "existujuci JSON kluc service accountu."
        )
    credentials = service_account.Credentials.from_service_account_file(
        credentials_path,
        scopes=["https://www.googleapis.com/auth/analytics.readonly"],
    )
    return BetaAnalyticsDataClient(credentials=credentials)


def fetch_weekly_metrics(
    client: BetaAnalyticsDataClient,
    profile: ClientProfile,
    start: date,
    end: date,
) -> WeeklyMetrics:
    """Jedno GA4 volanie za jedno obdobie. Volane dvakrat (tento tyzden,
    minuly tyzden) aby sa dalo pocitat tyzden-na-tyzden porovnanie."""

    metric_names = [
        "activeUsers",
        "sessions",
        "engagedSessions",
        "engagementRate",
        "screenPageViews",
    ]
    if profile.conversion_event_name:
        metric_names.append("keyEvents")

    request = RunReportRequest(
        property=f"properties/{profile.ga4_property_id}",
        date_ranges=[DateRange(start_date=str(start), end_date=str(end))],
        metrics=[Metric(name=m) for m in metric_names],
    )
    response = client.run_report(request)

    result = WeeklyMetrics(start_date=start, end_date=end)
    if response.rows:
        row = response.rows[0]
        values = {
            metric_names[i]: row.metric_values[i].value
            for i in range(len(metric_names))
        }
        result.active_users = int(float(values.get("activeUsers", 0)))
        result.sessions = int(float(values.get("sessions", 0)))
        result.engaged_sessions = int(float(values.get("engagedSessions", 0)))
        result.engagement_rate = float(values.get("engagementRate", 0))
        result.screen_page_views = int(float(values.get("screenPageViews", 0)))
        if profile.conversion_event_name:
            result.conversions = int(float(values.get("keyEvents", 0)))

    # Top kanaly - samostatne volanie, lebo ma inu dimenziu
    channel_request = RunReportRequest(
        property=f"properties/{profile.ga4_property_id}",
        date_ranges=[DateRange(start_date=str(start), end_date=str(end))],
        dimensions=[Dimension(name="sessionDefaultChannelGroup")],
        metrics=[Metric(name="sessions")],
    )
    channel_response = client.run_report(channel_request)
    result.top_channels = sorted(
        (
            (row.dimension_values[0].value, int(float(row.metric_values[0].value)))
            for row in channel_response.rows
        ),
        key=lambda pair: -pair[1],
    )[:3]

    return result


# ---------------------------------------------------------------------------
# 3) Vypoctova vrstva - VSETKY cisla sa pocitaju tu, v Pythone
# ---------------------------------------------------------------------------


def pct_change(current: float, previous: float) -> Optional[float]:
    """None namiesto delenia nulou - LLM dostane instrukciu to vynechat,
    nie vymysliet '+inf %' alebo podobny nezmysel."""
    if previous == 0:
        return None
    return round((current - previous) / previous * 100, 1)


@dataclass
class WeeklyComparison:
    current: WeeklyMetrics
    previous: WeeklyMetrics
    active_users_change_pct: Optional[float]
    sessions_change_pct: Optional[float]
    engagement_rate_change_pct: Optional[float]
    conversions_change_pct: Optional[float]


def compare_weeks(current: WeeklyMetrics, previous: WeeklyMetrics) -> WeeklyComparison:
    conversions_change = None
    if current.conversions is not None and previous.conversions is not None:
        conversions_change = pct_change(current.conversions, previous.conversions)

    return WeeklyComparison(
        current=current,
        previous=previous,
        active_users_change_pct=pct_change(current.active_users, previous.active_users),
        sessions_change_pct=pct_change(current.sessions, previous.sessions),
        engagement_rate_change_pct=pct_change(
            current.engagement_rate, previous.engagement_rate
        ),
        conversions_change_pct=conversions_change,
    )


# ---------------------------------------------------------------------------
# 4) LLM vrstva - dostane LEN predpocitane cisla, nikdy surove data
# ---------------------------------------------------------------------------


def build_narrative_prompt(profile: ClientProfile, comparison: WeeklyComparison) -> str:
    c, p = comparison.current, comparison.previous

    def fmt_pct(value: Optional[float]) -> str:
        if value is None:
            return "n/a (nedostatok dat na porovnanie)"
        sign = "+" if value >= 0 else ""
        return f"{sign}{value}%"

    lines = [
        f"Biznis: {profile.business_name}",
        f"Kontext: {profile.business_context}",
        f"Obdobie: {c.start_date} az {c.end_date} (predchadzajuci tyzden: "
        f"{p.start_date} az {p.end_date})",
        "",
        "PREDPOCITANE METRIKY (uz hotove cisla, nic nepocitaj sam):",
        f"- Aktivni pouzivatelia: {c.active_users} (zmena {fmt_pct(comparison.active_users_change_pct)})",
        f"- Relacie (sessions): {c.sessions} (zmena {fmt_pct(comparison.sessions_change_pct)})",
        f"- Miera zapojenia (engagement rate): {c.engagement_rate:.1%} "
        f"(zmena {fmt_pct(comparison.engagement_rate_change_pct)})",
        f"- Zobrazenia stranok: {c.screen_page_views}",
    ]
    if c.conversions is not None:
        lines.append(
            f"- Konverzie ({profile.conversion_event_name}): {c.conversions} "
            f"(zmena {fmt_pct(comparison.conversions_change_pct)})"
        )
    if c.top_channels:
        channels_str = ", ".join(f"{name}: {sessions}" for name, sessions in c.top_channels)
        lines.append(f"- Top 3 kanaly podla relacii: {channels_str}")

    lines += [
        "",
        "ULOHA: Napis 2-3 vety zhrnutia v bezneho jazyka (nie zargon) a presne "
        "JEDNO konkretne, akcne odporucanie na dalsi tyzden. Pouzivaj IBA cisla "
        "uvedene vyssie - ziadne dalsie cislo si nevymyslaj. Ak je zmena 'n/a', "
        "nespominaj percenta, len povedz ze zatial nie je s cim porovnat. Pis "
        f"v jazyku: {profile.language}.",
    ]
    return "\n".join(lines)


def generate_narrative(profile: ClientProfile, comparison: WeeklyComparison) -> str:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return (
            "[LLM naratil preskoceny - ANTHROPIC_API_KEY nie je nastaveny v .env. "
            "Predpocitane cisla vyssie su platne a pripravene na napojenie, "
            "len chyba posledny krok (Claude API volanie).]"
        )

    try:
        import anthropic
    except ImportError:
        return (
            "[Chyba: 'anthropic' balicek nie je nainstalovany. Spusti "
            "'pip install anthropic' a skus znova.]"
        )

    client = anthropic.Anthropic(api_key=api_key)
    prompt = build_narrative_prompt(profile, comparison)
    response = client.messages.create(
        model="claude-sonnet-4-5",
        max_tokens=400,
        messages=[{"role": "user", "content": prompt}],
    )
    return response.content[0].text


# ---------------------------------------------------------------------------
# 5) Delivery vrstva - email (SMTP)
# ---------------------------------------------------------------------------


def _smtp_config_from_env() -> Optional[dict]:
    """Nacita SMTP nastavenia z .env. Vrati None ak chyba cokolvek povinne -
    rovnaky graceful-skip vzor ako pri ANTHROPIC_API_KEY, aby skript fungoval
    aj bez emailu (napr. pri prvom testovani)."""
    host = os.environ.get("SMTP_HOST")
    user = os.environ.get("SMTP_USER")
    password = os.environ.get("SMTP_PASSWORD")
    recipients = os.environ.get("REPORT_RECIPIENT_EMAIL")
    if not all([host, user, password, recipients]):
        return None
    return {
        "host": host,
        "port": int(os.environ.get("SMTP_PORT", "587")),
        "user": user,
        "password": password,
        "recipients": [r.strip() for r in recipients.split(",") if r.strip()],
        "from_name": os.environ.get("SMTP_FROM_NAME", "GA4 Insight Agent"),
    }


def build_email_body(
    profile: ClientProfile, comparison: WeeklyComparison, narrative: str
) -> str:
    """Cely email je plain text (funguje vsade, ziadne HTML renderovanie
    problemy). Naratil je hore (co klient realne chce citat), cisla dole
    ako podklad/dokaz, nie hlavny obsah."""
    c = comparison.current

    def fmt_pct(value: Optional[float]) -> str:
        if value is None:
            return "n/a"
        sign = "+" if value >= 0 else ""
        return f"{sign}{value}%"

    lines = [
        f"Tyzdenny report - {profile.business_name}",
        f"Obdobie: {c.start_date} az {c.end_date}",
        "",
        narrative.strip(),
        "",
        "-" * 40,
        "Podrobne cisla (Python, deterministicke):",
        f"  Aktivni pouzivatelia: {c.active_users} (zmena {fmt_pct(comparison.active_users_change_pct)})",
        f"  Relacie: {c.sessions} (zmena {fmt_pct(comparison.sessions_change_pct)})",
        f"  Engagement rate: {c.engagement_rate:.1%} (zmena {fmt_pct(comparison.engagement_rate_change_pct)})",
        f"  Zobrazenia stranok: {c.screen_page_views}",
    ]
    if c.conversions is not None:
        lines.append(
            f"  Konverzie ({profile.conversion_event_name}): {c.conversions} "
            f"(zmena {fmt_pct(comparison.conversions_change_pct)})"
        )
    if c.top_channels:
        channels_str = ", ".join(f"{name}: {sessions}" for name, sessions in c.top_channels)
        lines.append(f"  Top 3 kanaly: {channels_str}")
    lines += [
        "",
        "-" * 40,
        "Automaticky vygenerovane - GA4 Weekly Insight Agent.",
    ]
    return "\n".join(lines)


def send_email_report(
    profile: ClientProfile, comparison: WeeklyComparison, narrative: str
) -> bool:
    config = _smtp_config_from_env()
    if config is None:
        print(
            "\n[Email preskoceny - SMTP_HOST/SMTP_USER/SMTP_PASSWORD/"
            "REPORT_RECIPIENT_EMAIL nie su vsetky nastavene v .env.]"
        )
        return False

    import smtplib
    from email.mime.text import MIMEText

    c = comparison.current
    subject = f"Tyzdenny report - {profile.business_name} ({c.start_date} - {c.end_date})"
    body = build_email_body(profile, comparison, narrative)

    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = subject
    msg["From"] = f"{config['from_name']} <{config['user']}>"
    msg["To"] = ", ".join(config["recipients"])

    try:
        with smtplib.SMTP(config["host"], config["port"]) as server:
            server.starttls()
            server.login(config["user"], config["password"])
            server.sendmail(config["user"], config["recipients"], msg.as_string())
        print(f"\n[Email odoslany na: {', '.join(config['recipients'])}]")
        return True
    except Exception as exc:  # siet/auth chyby - nech skript nespadne, len nahlasi
        print(f"\n[Chyba pri odosielani emailu: {exc}]")
        return False


# ---------------------------------------------------------------------------
# 6) Orchestracia
# ---------------------------------------------------------------------------


def run_weekly_report(profile: ClientProfile) -> None:
    if not profile.ga4_property_id:
        sys.exit("Chyba: GA4_PROPERTY_ID nie je nastavene v .env.")

    credentials_path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "")
    client = _get_client(credentials_path)

    today = date.today()
    # Posledny KOMPLETNY tyzden - vcera a 6 dni predtym, aby sa nezaratal
    # rozbehnuty (necely) dnesny den.
    current_end = today - timedelta(days=1)
    current_start = current_end - timedelta(days=6)
    previous_end = current_start - timedelta(days=1)
    previous_start = previous_end - timedelta(days=6)

    print(f"Vypocitavam za {profile.business_name} (property {profile.ga4_property_id})...")

    current = fetch_weekly_metrics(client, profile, current_start, current_end)
    previous = fetch_weekly_metrics(client, profile, previous_start, previous_end)
    comparison = compare_weeks(current, previous)

    print("\n=== Predpocitane metriky (Python, deterministicke) ===")
    print(f"Tento tyzden ({current.start_date} - {current.end_date}):")
    print(f"  Aktivni pouzivatelia: {current.active_users}")
    print(f"  Relacie: {current.sessions}")
    print(f"  Engagement rate: {current.engagement_rate:.1%}")
    print(f"  Zobrazenia stranok: {current.screen_page_views}")
    if current.conversions is not None:
        print(f"  Konverzie: {current.conversions}")
    if current.top_channels:
        print(f"  Top kanaly: {current.top_channels}")

    print("\n=== LLM naratil (Claude API) ===")
    narrative = generate_narrative(profile, comparison)
    print(narrative)

    send_email_report(profile, comparison, narrative)


if __name__ == "__main__":
    run_weekly_report(POPLATKOMER)
