<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo/yardbird-mark-dark.svg">
    <img src="assets/logo/yardbird-mark.svg" alt="Yardbird logo: a crimson bird perched on a Y-shaped branch" width="150">
  </picture>
</p>

<h1 align="center">Yardbird</h1>

<p align="center"><strong>One place for every Harvard event worth knowing about.</strong></p>

AC215 course project: a platform that pulls in events from Harvard departments, student organizations, nearby schools and the Boston/Cambridge community, cleans them up with LLMs, and ranks them for each user.

*Yardbird is the working product name; the repository keeps its original name, `opentowork`.*

---

## Table of Contents

- [Problem](#problem)
- [Motivation](#motivation)
- [Solution Overview](#solution-overview)
- [Features](#features)
- [System Architecture](#system-architecture)
- [Team Roles](#team-roles)
- [Tech Stack](#tech-stack)
- [Repository Structure](#repository-structure)
- [Roadmap](#roadmap)

---

## Problem

Events at Harvard are announced in too many places. To keep up, a student has to:

- follow dozens of Instagram accounts,
- join many departmental and club mailing lists,
- check several department, school and city websites,

and they still miss events that matter to them. There is no single place that collects these announcements, removes duplicates, and sorts them by relevance.

## Motivation

> *Why did I not know that Anthropic and the Prime Minister of Spain were coming to Harvard?*

High-profile talks, recruiting events and community gatherings happen all the time, but whether you hear about one depends on whether you happened to follow the right account or subscribe to the right list. We want students to find events without having to track every source themselves, and to get fewer emails in the process.

## Solution Overview

opentowork has four stages:

1. **Ingest** raw announcements from many sources: websites, mailing lists, social media and event platforms.
2. **Enrich** them with LLMs: extract structured event data, remove duplicates, categorize, and score how notable each event is.
3. **Rank** events for each user with a recommender trained on explicit feedback (likes and dislikes).
4. **Deliver** them through a web app, notifications and calendar integrations.

The main selling point is **source coverage**: integrating with as many sources as possible and turning them into one clean, chronological, categorized feed.

## Features

### Core (priority)

- **Multi-source event extraction.** Collect events from many sources and normalize them into one schema (title, time, location, host, description, category).
- **Chronological, categorized feed.** Events are listed by date and organized into sub-fields (e.g. tech, politics, arts, careers, local community).
- **Source and sign-up links.** Every event links back to its original source and to its registration or RSVP page, when there is one.

### Additional

- **Source recommendations.** Suggest new sources to add, such as Instagram accounts, websites and mailing lists.
- **Personalized recommendations.** Users like or dislike events, and a model learns their preferences over time.
- **Event similarity.** Embedding-based model of how similar events are, used for "more like this" and deduplication.
- **Priority surfacing.** High-priority and highly notable events are pushed to the top of the feed.
- **Notifications.** WhatsApp (and/or email) alerts for high-priority events.
- **Integrations.** Connect to Google Calendar, Gmail and WhatsApp, so event emails can be pulled out of the inbox and events added to the calendar automatically.
- **Similar users.** Find and compare users with similar event preferences.
- **Broad domain coverage.** Clubs and schools, politics and news (e.g. immigration policy), local community events, and more.

## System Architecture

Each component runs in its own Docker container and is deployed as a microservice on Kubernetes.

```
                ┌──────────────────────────────────────────────┐
                │                  Ingestion                   │
                │  Scrapers (K8s CronJobs) · Mailing-list      │
                │  parser · Social/platform connectors         │
                └───────────────────────┬──────────────────────┘
                                        │ raw announcements
                                        ▼
                              ┌───────────────────┐
                              │  Queue (Redis /   │
                              │  RabbitMQ) + DLQ  │
                              └─────────┬─────────┘
                                        ▼
                ┌──────────────────────────────────────────────┐
                │        LLM Enrichment Workers (HPA)          │
                │  Extraction · Dedup · Categorization ·       │
                │  Notability scoring                          │
                └───────────────────────┬──────────────────────┘
                                        ▼
                         ┌─────────────────────────────┐
                         │   Postgres + pgvector       │
                         │   events · users · feedback │
                         └──────┬───────────────┬──────┘
                                │               │
                                ▼               ▼
                   ┌────────────────────┐  ┌────────────────────┐
                   │ Recommender / ML   │  │ API (FastAPI)      │
                   │ Embeddings · User  │◄─┤ Auth · Feed ·      │
                   │ vectors · Ranking  │  │ Feedback           │
                   └────────────────────┘  └─────────┬──────────┘
                                                     │
                              ┌──────────────────────┼──────────────────────┐
                              ▼                      ▼                      ▼
                        Web Frontend        Notifier (WhatsApp /     Calendar links
                                                 email)
```

**How it maps onto Kubernetes:**

| Component | K8s resource | Notes |
|---|---|---|
| Scrapers / source connectors | `CronJob` | Scheduled per source, with retries and a dead-letter queue |
| Message queue | `Deployment` / `StatefulSet` | Redis or RabbitMQ |
| LLM enrichment workers | `Deployment` + `HorizontalPodAutoscaler` | Scales out when a large batch of emails or posts arrives |
| API, recommender, notifier | `Deployment` | Exposed through an `Ingress` |
| Database | Managed Postgres or `StatefulSet` | `pgvector` for embeddings |

## Team Roles

Each of the five roles owns one part of the system and the MLOps/LLMOps practices for that part.

| # | Role | Owns | MLOps / LLMOps story |
|---|---|---|---|
| 1 | **Ingestion** | Scrapers, mailing-list inbox parser, social/platform sources, queue producers | Scrapers as K8s CronJobs; retries and a dead-letter queue; per-source health alerts (e.g. *"Gazette scraper returned 0 events today"*) |
| 2 | **LLM Enrichment** | Extraction prompts, deduplication, notability scoring, labeled eval set | Prompt versioning; eval suite in CI; Langfuse tracing; cost and latency per event; model comparison (cheap vs. strong model) |
| 3 | **Platform / Infra** | Cluster, Helm charts or ArgoCD, CI/CD, Postgres + pgvector, secrets, monitoring stack | GitHub Actions pipeline; autoscaling workers; Prometheus/Grafana dashboards; staging vs. prod environments |
| 4 | **Recommender / ML** | Embedding service, user vectors, ranking model, similar-users feature | MLflow experiment tracking; model registry; scheduled retraining pipeline; offline metrics and A/B testing |
| 5 | **Product / Serving** | FastAPI backend, web frontend, auth, WhatsApp/email notifier, calendar links | API load testing; notification delivery tracking; collecting the like/dislike feedback the recommender depends on |

## Tech Stack

| Layer | Technologies |
|---|---|
| Containers and orchestration | Docker, Kubernetes, Helm / ArgoCD |
| Messaging | Redis or RabbitMQ |
| Data | PostgreSQL, pgvector |
| LLM | LLM APIs for extraction and scoring, Langfuse for tracing |
| ML | Embedding models, MLflow |
| Backend | Python, FastAPI |
| Frontend | Web app (framework TBD) |
| CI/CD | GitHub Actions |
| Monitoring | Prometheus, Grafana |
| Integrations | Google Calendar, Gmail, WhatsApp |

## Repository Structure

*Proposed layout, to be updated as the project develops.*

```
opentowork/
├── ingestion/        # Scrapers, mailing-list parser, source connectors
├── enrichment/       # LLM extraction, dedup, scoring, prompts, evals
├── recommender/      # Embeddings, ranking model, training pipelines
├── api/              # FastAPI backend
├── frontend/         # Web app
├── notifier/         # WhatsApp / email notifications
├── infra/            # Helm charts, K8s manifests, Terraform, monitoring
├── assets/logo/      # Brand assets: mark, wordmark, app icon
└── .github/workflows # CI/CD pipelines
```

## Roadmap

- [ ] **Milestone 1: MVP pipeline.** Ingest a handful of high-value sources (e.g. Harvard Gazette, department calendars, one mailing list), extract events with an LLM, and display a chronological feed.
- [ ] **Milestone 2: Enrichment quality.** Labeled eval set, dedup, categorization, notability scoring, and the eval suite running in CI.
- [ ] **Milestone 3: Personalization.** Like/dislike feedback, embeddings, a first ranking model, and MLflow tracking.
- [ ] **Milestone 4: Delivery.** Notifications, calendar integration, and auth.
- [ ] **Milestone 5: Production MLOps.** Autoscaling, monitoring dashboards, scheduled retraining, staging and prod environments, and A/B testing.

---

*AC215, Harvard University*
