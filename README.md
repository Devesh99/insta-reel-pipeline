<a name="top"></a>

<p align="center">
  <img src="assets/hero-banner.svg" alt="insta-reel-pipeline banner" width="100%">
</p>

<h1 align="center">insta-reel-pipeline</h1>

<p align="center"><b>Paste one prompt, give an Instagram handle, get every reel analyzed + a scorecard + 3 viral-backed action items. Zero API keys.</b></p>

<p align="center">
  <a href="https://github.com/Devesh99/insta-reel-pipeline/actions/workflows/ci.yml"><img src="https://github.com/Devesh99/insta-reel-pipeline/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-15803D" alt="MIT License"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white" alt="Python 3.11+"></a>
  <a href="https://modelcontextprotocol.io/"><img src="https://img.shields.io/badge/MCP-2.x-4B5563" alt="MCP 2.x"></a>
  <a href="https://github.com/yt-dlp/yt-dlp"><img src="https://img.shields.io/badge/yt--dlp-powered-4B5563" alt="yt-dlp"></a>
  <img src="https://img.shields.io/badge/API_Keys_Required-0-15803D" alt="Zero API Keys Required">
</p>

## 🚀 Paste This Prompt (Fastest Setup)

Copy and paste this into **Antigravity, Claude Code, Cursor, or any MCP-capable agent** — replace `@handle` with the Instagram profile you want to analyze:

```text
Set up https://github.com/Devesh99/insta-reel-pipeline by reading llms-install.md
from that repo and configuring the `insta-reel-pipeline` MCP server using uvx
(preserve my existing MCP servers, no API keys needed).

Then analyze https://www.instagram.com/@handle end-to-end:
1. Collect all visible public reel URLs and view counts from /reels/ (pause if a login wall appears).
2. Call `prepare_profile` to download them politely with yt-dlp and summarize metadata.
3. Inspect each downloaded video natively with your multimodal reader and save analyses via `save_reel_analysis`.
4. Call `generate_profile_report` to build the scorecard.
5. Search the web for current viral patterns in this creator's niche and give me 3 specific, data-backed action items to improve.
```

> [!TIP]
> **Already installed?** Just ask your AI: *"Analyze `@handle` using `insta-reel-pipeline`."*
> The server exposes its full workflow via MCP prompts (`analyze_instagram_profile`, `reel_analysis_template`).

## Table of Contents

- [Paste This Prompt](#-paste-this-prompt-fastest-setup)
- [About](#-about)
- [Why This Pipeline](#-why-this-pipeline)
- [How It Works](#%EF%B8%8F-how-it-works)
- [Manual Setup (uvx)](#-manual-setup-uvx)
- [MCP Tools & Prompts](#-mcp-tools--prompts)
- [CLI Usage](#-cli-usage)
- [Sample Output](#-sample-output)
- [Project Layout](#%EF%B8%8F-project-layout)
- [Roadmap](#%EF%B8%8F-roadmap)
- [Contributing](#-contributing)
- [License](#-license)

## 💡 About

Most Instagram video-analysis repos bundle three fragile things together: a heavy FastAPI/SQLite backend, `instaloader` scraping (which hits `429 Too Many Requests` immediately), and mandatory Gemini/OpenAI API keys just to transcribe and describe each video.

`insta-reel-pipeline` replaces all of that with a tiny, local-first toolkit:

- **Zero API keys.** Download reels locally and let your multimodal AI host inspect frames, audio, and transcripts natively.
- **Zero-clone install.** Runs straight from GitHub via `uvx` — no virtualenv juggling, no hardcoded paths, no required env vars (defaults to `~/.insta-reel-pipeline/data`).
- **One-shot prep.** `prepare_profile` writes the manifest, politely downloads missing reels with `yt-dlp` (optional `--cookies-from-browser` for logged-in sessions), builds `metadata_summary.json`, and hands the agent every unanalyzed video + template in one call.
- **Built-in scorecard & niche benchmarking.** Rolls per-reel markdown analyses into category averages, engagement rates, and top/bottom rankings.

## ✨ Why This Pipeline

| | Legacy MCP Video Analyzers | `insta-reel-pipeline` |
|---|---|---|
| **Setup** | Clone + venv + backend + DB + `.env` | **1 copy-paste prompt (or `uvx`)** |
| **AI backend** | Requires separate Gemini / OpenAI API key | **Host AI native (no extra key)** |
| **Downloader** | `instaloader` (frequent unauthenticated `429`s) | **`yt-dlp` with polite sleep & resume** |
| **Orchestration** | Manual multi-step scripts | **`prepare_profile` + built-in MCP prompts** |
| **Output** | Raw per-video text dump | **Scorecard + rankings + 3 viral-gap actions** |

## ⚙️ How It Works

<p align="center">
  <img src="assets/architecture.svg" alt="insta-reel-pipeline 4-step architecture diagram" width="100%">
</p>

1. **Manifest** — Collect public reel URLs and view counts into `reels_manifest.json` (via browser or `create_manifest`).
2. **Download** — `prepare_profile` sequentially fetches each video + `.info.json` via `yt-dlp` with polite delays and resume support, then builds `metadata_summary.json`.
3. **MCP + Host AI** — Your AI host inspects each video natively (no external API key) and persists structured breakdowns via `save_reel_analysis`.
4. **Scorecard** — `generate_profile_report` builds `profile_report.md` with category benchmarks, engagement rates, and top/bottom rankings.

## ⚡ Manual Setup (`uvx`)

Requires [`uv`](https://docs.astral.sh/uv/) (`curl -LsSf https://astral.sh/uv/install.sh | sh` on macOS/Linux, or `irm https://astral.sh/uv/install.ps1 | iex` on Windows).

Add this to your MCP config (`~/.gemini/config/mcp_config.json`, `claude_desktop_config.json`, or `~/.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "insta-reel-pipeline": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/Devesh99/insta-reel-pipeline",
        "insta-reel-pipeline-mcp"
      ]
    }
  }
}
```

Or with Claude Code:

```bash
claude mcp add insta-reel-pipeline -- uvx --from git+https://github.com/Devesh99/insta-reel-pipeline insta-reel-pipeline-mcp
```

Data is saved to `~/.insta-reel-pipeline/data` by default (override anytime with `REEL_PIPELINE_DATA_DIR`).

See [`llms-install.md`](llms-install.md) for the machine-readable agent setup guide.

## 🧰 MCP Tools & Prompts

| Tool | What it does |
|---|---|
| `prepare_profile` | **Start here:** update manifest, download missing reels, summarize metadata, and return unanalyzed videos + analysis template |
| `create_manifest` | Create or update `reels_manifest.json` from raw URLs or `{url, views}` entries |
| `download_reel` | Download a single Instagram reel (video + `.info.json`) via `yt-dlp` |
| `download_from_manifest` | Politely batch-download reels from `reels_manifest.json` with sleep + resume |
| `build_metadata_summary` | Merge `.info.json` files and manifest view counts into `metadata_summary.json` |
| `list_profile_videos` | Return local video paths, sizes, views, and analyzed status |
| `save_reel_analysis` | Save a structured per-reel analysis to `<data_dir>/results/<profile>/<id>.md` |
| `aggregate_profile_stats` | Compute overall stats, category averages, and top/bottom engagement rankings |
| `generate_profile_report` | Generate a shareable Markdown scorecard (`profile_report.md`) |

**Built-in MCP Prompts:** `analyze_instagram_profile(profile_or_url)` · `reel_analysis_template()`

## 💻 CLI Usage

```bash
# Save URLs to a manifest
uvx --from git+https://github.com/Devesh99/insta-reel-pipeline insta-reel-pipeline manifest my_handle \
  https://www.instagram.com/reel/ID1/ https://www.instagram.com/reel/ID2/

# Batch-download from a manifest JSON (2s polite delay; optional --cookies-from-browser chrome)
uvx --from git+https://github.com/Devesh99/insta-reel-pipeline insta-reel-pipeline batch \
  ~/.insta-reel-pipeline/data/videos/my_handle/reels_manifest.json --sleep 2

# Build metadata_summary.json, aggregate JSON stats, and Markdown scorecard
uvx --from git+https://github.com/Devesh99/insta-reel-pipeline insta-reel-pipeline summarize my_handle
uvx --from git+https://github.com/Devesh99/insta-reel-pipeline insta-reel-pipeline aggregate my_handle
uvx --from git+https://github.com/Devesh99/insta-reel-pipeline insta-reel-pipeline report my_handle
```

## 📊 Sample Output

See **[`examples/sample_report.md`](examples/sample_report.md)** for a full scorecard generated by `insta-reel-pipeline report`.

## 🗂️ Project Layout

```
insta-reel-pipeline/
├── assets/
│   ├── hero-banner.svg          # Minimalist README hero banner
│   └── architecture.svg         # 4-step pipeline diagram
├── examples/
│   └── sample_report.md         # Example shareable Markdown scorecard
├── prompts/
│   └── reel_analysis.md         # Standalone copy of the analysis template
├── src/insta_reel_pipeline/
│   ├── downloader.py            # yt-dlp wrapper, handle normalization, manifest builder
│   ├── metadata.py              # metadata_summary.json builder
│   ├── aggregator.py            # Category averages & top/bottom rankings
│   ├── report.py                # Shareable Markdown scorecard generator
│   ├── prompts.py               # Built-in MCP prompt templates
│   ├── mcp_server.py            # API-key-free mcp 2.x server
│   └── cli.py                   # CLI entrypoints
├── tests/                       # Fast offline pytest suite
├── llms-install.md              # Agent-readable zero-clone install & workflow guide
├── llms.txt                     # Compact LLM sitemap
├── pyproject.toml
├── LICENSE
└── README.md
```

## 🗺️ Roadmap

- [x] Polite `yt-dlp` single & manifest batch downloader with skip-existing + multi-format support
- [x] Optional `--cookies-from-browser` support for logged-in sessions
- [x] Zero-clone `uvx` setup + `~/.insta-reel-pipeline/data` safe default
- [x] One-shot `prepare_profile` tool, `create_manifest`, and built-in MCP prompts
- [x] `llms-install.md`, `llms.txt`, and 1-box copy-paste prompt
- [x] Shareable Markdown scorecard (`report` CLI & `generate_profile_report` MCP tool)
- [x] Offline `pytest` unit tests + GitHub Actions CI
- [ ] Publish package to PyPI (`uvx insta-reel-pipeline`)
- [ ] Hook-pattern & caption-consistency extractor across reels
- [ ] Optional local-file transcription fallback (`faster-whisper`) for text-only hosts

## 🤝 Contributing

Issues and pull requests are welcome!

1. Fork the repo and create a branch from `main`.
2. Keep dependencies minimal and **zero-API-key by default**.
3. Never commit downloaded media, private manifests, or `.env` files (`data/` is gitignored).
4. Run `pytest` and open a PR with a brief summary of what changed.

## 📃 License

Released under the [MIT License](LICENSE).

<p align="center"><a href="#top">Back to top ↑</a></p>
