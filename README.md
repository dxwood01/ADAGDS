# ADAGDS — Adaptive Distributed Application Generation & Deployment System

A distributed computing project that **analyzes system resources**, decides how many apps to build, and **generates multiple independent web applications in parallel** from a single shared codebase — each driven by its own JSON configuration.

## What It Does

1. **Analyzes** CPU cores, RAM, and system load in real time
2. **Decides** how many applications to generate (1–20) based on available resources
3. **Distributes** build jobs across parallel workers using `ProcessPoolExecutor`
4. **Generates** fully independent, standalone web applications — each in its own folder
5. **Deploys** each app to a unique URL (`/apps/app01/`, `/apps/app02/`, …)
6. **Streams** live build logs to the dashboard over SSE (Server-Sent Events)

## Project Structure

```
ADAGDS/
├── master/
│   └── server.py          # Master node — Flask API, job coordinator, resource analyzer
├── workers/
│   └── worker.py          # Worker node — generates one app from a config + template
├── template/
│   ├── index.html         # Shared base HTML template
│   ├── style.css          # Shared base CSS template
│   └── app.js             # Shared base JS template (with {{PLACEHOLDERS}})
├── configs/
│   └── app01.json         # One JSON config per app (up to 20)
├── dashboard/
│   ├── index.html         # Web dashboard UI
│   ├── style.css          # Dashboard styles
│   └── dashboard.js       # Dashboard logic (SSE, resource display, app gallery)
├── output/                # Generated apps land here (git-ignored)
├── logs/                  # Runtime logs (git-ignored)
├── requirements.txt
└── README.md
```

## Quick Start

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Add config files

Place one `.json` file per app in the `configs/` folder (up to 20). See [Config Format](#config-format) below.

### 3. Start the server

```bash
cd master
python server.py
```

### 4. Open the dashboard

```
http://localhost:5000
```

Click **Generate Apps** — the system analyzes resources, spawns parallel workers, and builds all apps. Watch the live log stream as each worker completes.

### 5. Open a generated app

```
http://localhost:5000/apps/app01/
http://localhost:5000/apps/app02/
...
```

## Config Format

Each `configs/appXX.json` file defines one application:

```json
{
  "app_name": "QuranApp",
  "title": "QuranApp — Daily Verses",
  "theme_color": "#16a34a",
  "accent_color": "#4ade80",
  "background_color": "#f0fdf4",
  "text_color": "#14532d",
  "welcome_message": "Assalamu Alaikum",
  "author": "Ahmed",
  "description": "A Quran reading companion.",
  "logo_emoji": "📖",
  "primary_font": "Georgia",
  "footer_text": "© 2024 Ahmed",
  "features": ["search", "bookmark", "offline", "darkMode"],
  "nav_links": [
    { "label": "Recite", "href": "#features" },
    { "label": "Live Verses", "href": "#live-data" }
  ],
  "api_source": {
    "type": "quran",
    "label": "Al-Fatiha (Ayah 1–20)",
    "urls": [
      "https://api.alquran.cloud/v1/ayah/1/editions/quran-simple,en.asad",
      "https://api.alquran.cloud/v1/ayah/2/editions/quran-simple,en.asad"
    ]
  }
}
```

### Supported `api_source` types

| Type           | API                           | Data                               |
| -------------- | ----------------------------- | ---------------------------------- |
| `quran`        | alquran.cloud                 | Arabic ayahs + English translation |
| `hadith`       | dua-data-api.vercel.app       | Bukhari / Muslim / Abu Dawud       |
| `books`        | openlibrary.org               | Book catalog search results        |
| `country`      | restcountries.com             | Country profiles                   |
| `joke`         | official-joke-api.appspot.com | Random jokes                       |
| `universities` | universities.hipolabs.com     | University lists by country        |
| `fact`         | catfact.ninja                 | Random facts                       |

All APIs are free and require no API key.

## Quran Reader (Special Feature)

The system includes a dedicated **Quran Reader** generator that accepts a full Quran JSON file and generates a complete standalone reader app.

### How to use

1. Open the dashboard → go to **Config Files** tab
2. Scroll to **"Quran Reader Generator"**
3. Upload the Quran JSON file (format: array of ayah objects)
4. The app is instantly generated at `http://localhost:5000/apps/QuranReader/`

### Quran Reader features

- All 6,236 ayahs with Arabic text (`AyahTextMuhammadi`)
- Urdu translation and full Tafseer per ayah
- Word-by-word meaning breakdown
- Navigate by Surah (114) or Parah/Juz (30)
- Full-text search across Arabic, Urdu, and Tafseer
- Virtual scrolling — smooth even with thousands of ayahs
- Sajda markers, Bismillah auto-display

### Expected JSON format

```json
[
  {
    "AyahNumber": 1,
    "AyahTextMuhammadi": "بِسْمِ اللّٰهِ الرَّحْمٰنِ الرَّحِيْمِ",
    "Id": 1,
    "ParahNumber": 1,
    "SurahName": "الفاتحة",
    "SurahNameEnglish": "Al-Faatiha",
    "SurahNumber": 1,
    "Sajda": 0,
    "Tafseer": "...",
    "Translation": "اللہ کے نام سے جو رحمان و رحیم ہے",
    "Words": "بِ : سے | اسْمِ : نام | ..."
  }
]
```

## Running a Generated App on Another Device

Each generated app is **3 static files** with no server dependency.

**Option A — Open directly:**
Copy the `output/app01/` folder and double-click `index.html`.

**Option B — Python local server (recommended):**

```bash
cd output/app01
python -m http.server 8080
# Open http://localhost:8080
```

**Option C — Deploy online free:**
Drag the app folder to [netlify.com/drop](https://netlify.com/drop) → get a live public URL instantly.

## How Distributed Execution Works

```
Master Node (server.py)
│
├── GET /api/resources   → reads CPU cores, RAM, CPU load via psutil
├── Adaptive Decision    → calculates safe worker count (≤ 20)
├── ProcessPoolExecutor  → spawns N parallel worker processes
│
Worker Node × N (worker.py)
│
├── Reads configs/appXX.json
├── Copies template/ files
├── Replaces all {{PLACEHOLDERS}} with config values
└── Writes output/appXX/ as a complete standalone project
```

The master streams build events to the dashboard via **SSE** so you see each worker's progress in real time.

## Fault Tolerance

- Failed worker jobs are caught and logged — the rest continue
- Each worker runs in an isolated process — one crash cannot affect others
- The system guarantees at least 1 app is always generated even under low resources

## Requirements

- Python 3.10+
- pip packages: `flask`, `psutil`
- Browser: any modern browser (Chrome, Firefox, Edge)
- Network: required only for the live API data fetch inside generated apps

## Author

**Sulman Dawood**

- GitHub: [@dxwood01](https://github.com/dxwood01)
- LinkedIn: [Sulman Dawood](https://linkedin.com/in/sulman-dawood-552b5234a)

**If you find this project useful, please consider giving it a star ⭐**
