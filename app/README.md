# JEDA Application Structure

Aplikasi mobile pendamping kesehatan mental interaktif berbasis Generative AI (**Shirley**) untuk mahasiswa Telkom University Surabaya.

## Directory Layout

- `api/` — Backend REST API menggunakan **Python Flask**, **PostgreSQL (`pgvector`)**, **JWT**, dan **Gemini API**.
- `mobile/` — Aplikasi mobile **Flutter** (Android 10+ / iOS) dengan arsitektur berlapis (`core`, `data`, `domain`, `ui/features`).
