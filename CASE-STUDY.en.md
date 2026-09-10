# Case Study: Weekly GA4 Insight Agent

**Automated reporting with an AI-generated narrative — designed, built, and deployed for poplatkomer.sk**

*Tomáš Galan — AI-augmented builder | [github.com/comastomas/ga4-weekly-insight-agent](https://github.com/comastomas/ga4-weekly-insight-agent)*

---

## The problem

Most small and medium businesses have Google Analytics set up, but almost nobody checks it regularly. That's not a lack of interest — it's a lack of time and appetite to interpret charts and percentages every week. The result: the data exists, but nobody acts on it.

Neither Google Analytics nor Looker Studio solves this. They show numbers — but turning those numbers into an interpretation and a recommendation still requires a person to sit down and do it. In practice, that step gets skipped.

## The solution

The agent runs once a week, on its own, and does three things in a strictly separated order:

```
GA4 Data API  →  Python (deterministic calculations)  →  Claude API (narrative)  →  Email
```

1. **GA4 Data API** pulls real data for the last completed week — active users, sessions, engagement rate, page views, top traffic channels.
2. **Python** computes every number — week-over-week percentage changes, comparisons against the prior period. This is a deliberate architectural choice: the AI never calculates figures itself.
3. **Claude API** receives only the already-computed, verified numbers — never raw data — and writes 2-3 sentences of plain-language summary plus exactly one concrete, actionable recommendation for the following week.
4. **Email** delivers the finished report automatically, with nobody needing to log in anywhere.

This separation of responsibilities (Python calculates, the AI only describes) isn't a minor detail — it's the main reason this kind of report can be trusted. The AI has no opportunity to invent a number that isn't in the data.

## What it looks like in practice

A real output from a run against poplatkomer.sk (low traffic, since this is currently test data from a development environment — but the mechanics are identical to a production deployment):

> *"This week the site had 2 active users and 3 sessions. Due to insufficient comparable data from the previous week, a trend cannot be determined yet. Recommendation: share the fee calculator link in relevant online investing communities to start generating measurable traffic for comparison."*

Short, specific, no jargon — exactly what a business owner reads in 15 seconds on their phone.

## Proof, not a promise

This isn't a concept on paper. Three things can be verified directly:

- **The code is public** — [github.com/comastomas/ga4-weekly-insight-agent](https://github.com/comastomas/ga4-weekly-insight-agent), including the full commit history.
- **The automation runs in the cloud** — on GitHub Actions, every Monday, independent of any laptop being on. The status badge in the README shows the live state of the last run.
- **End-to-end functionality is confirmed** — a real connection to the poplatkomer.sk Google Analytics 4 property via a read-only service account, a real Claude API call, a real delivered email.

## Running cost

| Item | Value |
|---|---|
| Claude API price (Sonnet) | $2 / $10 per million tokens |
| One weekly report (≈ 800 tokens) | ≈ $0.004 |
| **Per year, one client (52 reports)** | **≈ $0.20** |

Infrastructure (GitHub Actions) runs within the free tier. The only real cost is Claude API token usage — a matter of cents per client per year.

## Data security

The access account (a Google service account) has read-only (Viewer) permission at the GA4 property level only — it cannot change or delete anything, only read aggregated metrics. The client remains the owner of their Google Analytics account at all times.

## Why it scales

Each client gets their own `ClientProfile` — a small configuration object defining the GA4 property, language, what counts as a "conversion" for that business, and a short business context for the AI narrative. Adding a new client means adding a new profile, not rewriting logic. The same code reporting on poplatkomer.sk today can reliably report on an e-commerce store, a service business, or a local company tomorrow.

## About the author

Tomáš Galan is an independent freelancer focused on data analytics and automation for small and medium businesses in the Slovak/Czech market. He works as an AI-augmented builder — using AI tools as a natural part of the workflow, not as a substitute for understanding what's actually being built. This case study is the first public proof of that approach: from idea to a working, automated, verifiable production system.

---

*Contact: galantomi@gmail.com*
