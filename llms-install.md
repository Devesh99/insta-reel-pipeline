# Installing `insta-reel-pipeline` (For AI Agents)

## Make a reel from a local checkout

Use the checkout for local changes. Run `uv run --locked insta-reel-pipeline studio` for the browser editor, or start `uv run --locked insta-reel-pipeline-mcp` from the project directory for the agent tools.

1. Use the `draft_reel(idea, audience, series)` prompt to write a fresh brief. Never include private source scripts in examples or commits.
2. Call `plan_reel(brief)` with the spoken script and optionally two opening cards, a pivot, a question and ordered visuals. Share the returned kit path. Timing is estimated unless given a matching word transcript.
3. With media supplied for editing, call `render_reel(source, brief, broll, preview=true)`. Review captions, sound and framing before exporting with `preview=false`. Keep reference downloads separate.
4. Use `compare_hooks(a, b)` with same-age Insights to suggest the next test. Do not publish on the creator's behalf.

This file is written for AI coding agents and assistants (Antigravity, Claude Code, Claude Desktop, Cursor, Windsurf, Codex) setting up `insta-reel-pipeline` on a user's behalf.

## Prerequisites
- `uv` / `uvx` installed (`https://docs.astral.sh/uv/`). If missing, install it:
  - macOS / Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
  - Windows (PowerShell): `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
- **No API keys required.** This server uses the host AI's native multimodal video/file reader.
- **No `git clone` required.** Run straight from GitHub via `uvx`.

## MCP Server Configuration (Zero-Clone)

Add this entry to the user's MCP config file without overwriting existing servers:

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

Default data directory (automatic, no env var needed): `~/.insta-reel-pipeline/data`.
To override it, optionally set `"env": { "REEL_PIPELINE_DATA_DIR": "/custom/path" }`.

### Common Config File Locations
- **Antigravity:** `~/.gemini/config/mcp_config.json`
- **Claude Desktop (macOS):** `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Claude Desktop (Windows):** `%APPDATA%\Claude\claude_desktop_config.json`
- **Cursor:** `~/.cursor/mcp.json`
- **Claude Code:** run `claude mcp add insta-reel-pipeline -- uvx --from git+https://github.com/Devesh99/insta-reel-pipeline insta-reel-pipeline-mcp`

## Verification
After adding the config, reload MCP servers (if supported) or run a quick check:
```bash
uvx --from git+https://github.com/Devesh99/insta-reel-pipeline insta-reel-pipeline --help
```

## End-to-End Analysis Workflow (When the user gives `@handle` or an Instagram URL)
1. **Collect public reel URLs:** If browser tools are available, open `https://www.instagram.com/<handle>/reels/` and gather visible reel URLs + view counts. Pause cleanly if Instagram shows a login wall — never attempt to bypass it.
2. **Prepare in one call:** Call `prepare_profile(profile="<handle>", urls=[...])`.
   - Creates/merges `reels_manifest.json`
   - Politely downloads missing reels via `yt-dlp` (with 2s delay + resume; optional `cookies_from_browser` e.g. `"chrome"` if the user requests full logged-in access)
   - Builds `metadata_summary.json`
   - Returns `unanalyzed_videos` and `analysis_template`
3. **Analyze natively:** Inspect each video in `unanalyzed_videos` directly with your host's multimodal video/file reader (`frames` + `audio`; switch to `frames` + `transcript` for files >10 MB). Use parallel subagents for large batches (>8 reels).
4. **Save each analysis:** Call `save_reel_analysis(profile, reel_id, content)` matching `analysis_template` (make sure the `Category: \`<slug>\`` line is present).
5. **Generate report:** Call `generate_profile_report(profile)` and `aggregate_profile_stats(profile)`.
6. Use the report's coverage and medians to propose three tests. Describe what stays fixed and what the creator should measure. Avoid causal claims from public counts.
