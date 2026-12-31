# Reel Studio

Turn a talking-head recording into a vertical MP4. Rehearse a script, try two opening cards, plan cutaways, and check the finished edit before posting. The editor runs on your computer without an Instagram login or API key.

## Start here

**Windows** — double-click [Start Studio.cmd](Start%20Studio.cmd) in the downloaded project folder. It opens the editor in your browser. Keep the terminal window open until you've saved your files.

**From a terminal** — install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run this in the project directory. The first launch installs Python dependencies and the bundled FFmpeg encoder.

```sh
uv run --locked insta-reel-pipeline studio
```

If another program has the project's Python environment open, use `uv run --isolated --locked insta-reel-pipeline studio`. For a headless launch, add `--no-browser` and open the printed loopback URL on the same computer.

1. **Script** — choose **Scripts** for a saved brief or **New** for a blank page. Enter only words you'll say. Try **A/B** for two on-screen cards. Use **Rehearse** to follow the teleprompter. Adjust words per minute to your delivery.
2. **Shot list** — click any beat to preview it. Paste the first words of the turn under **Series & timing** to bring the camera back to your face there. **Shoot kit** downloads a ZIP. Open `shoot.html` for a printable sheet, or load `brief.json` back into Studio.
3. **Export** — choose your recording with sound. Add optional photos or clips in shot order. Set your eye height if the inset crowds your face. Render a **Quick draft** and check the first consonant, final word, caption sync and framing. Switch to **Full HD** and render again.
4. **Save MP4** and **Timed kit** before stopping the server with Ctrl+C. The browser session uses temporary storage. The timed kit includes updated subtitles and a plan for the edited take.

The illustrated storyboard is a layout preview. Your footage supplies the finished video and all its sound. With no cutaways, the presenter stays full frame. Use original or licensed media.

## What gets edited

- A clean opening card for up to 4.5 seconds, a brief serif title, optional cutaways in the top 42%, a clear moment at the pivot and a one-second closing hold. The suggested 31–42 seconds is an editorial target. The editor preserves the spoken take.
- Short lowercase italic captions and a warm grade. The editor shortens detected silence while preserving picture and audio sync. It cannot identify filler words or track faces. You can disable pause trimming.
- 1080×1920 at 30 fps, H.264 CRF 18, yuv420p, fast-start MP4 and 48 kHz AAC at 192 kbps. Voice processing targets −16 LUFS. Drafts are 360×640.
- MP4, MOV, MKV, WebM or M4V recordings with 1–180 seconds of edited speech. Up to 24 cutaways can also use JPEG, PNG or WebP. The browser accepts under 2 GiB per submission. Short sets of clips cycle in order.

**Caption accuracy.** Studio estimates timings from the script, available speech time and pauses. For closer sync, attach word timestamps from the original, untrimmed take in **Framing & subtitle timing**. The timed words supply the caption text. Use a JSON array like the one below, a `words` object field, or Whisper JSON with `segments[].words`. Times are non-overlapping seconds. Check a draft even with a transcript.

```json
[{"word":"Look","start":0.2,"end":0.55},{"word":"closer.","start":0.6,"end":1.25}]
```

## Test the opening

Change one thing between A and B. Keep the recording, length and audience type similar. If available, [Instagram Trial Reels](https://about.fb.com/news/2024/12/trial-reels-try-content-non-followers-first-see-what-perfoms-best/) can help you test with non-followers. Record both versions at the same age.

Under **Export → Compare A/B results**, enter accounts reached, length and average watch seconds. Add likes, sends and hours since posting when available. Leave unknown counts empty. Compare watch seconds, average watch as a share of length and actions per 1,000 accounts reached. Repeat the promising opening on another story. Two posts cannot isolate cause or guarantee distribution.

## Command line

```sh
uv run insta-reel-pipeline doctor
uv run insta-reel-pipeline plan --demo -o data/first-kit.zip
uv run insta-reel-pipeline plan data/script.txt --hook "When did you last change your mind about someone?"
uv run insta-reel-pipeline render data/take.mp4 --brief data/brief.json --preview -o data/draft.mp4
uv run insta-reel-pipeline render data/take.mp4 --brief data/brief.json --broll data/window.jpg data/street.mov -o data/final.mp4
uv run insta-reel-pipeline compare examples/hooks.json
```

See the [example brief](src/insta_reel_pipeline/studio/example.json) and [example metrics](examples/hooks.json). Only `script` is required in a brief. Use `--variant B` to select the alternate card, `--words data/words.json` to supply timing, or `--no-trim` to keep pauses. A render also writes a matching `-kit.zip`. Existing outputs are protected unless you supply `--overwrite`.

## Local files and privacy

When launched from this checkout, Studio discovers top-level `data/*_recipe.md` files. Use `studio --no-recipes` for the public demo only, or `studio --recipe path/to/brief.json` to choose a specific file. Markdown recipes use headings like `### Script 1 — Title (Series)` followed by bold bullet labels such as `- **Spoken Script:**` and quoted lines. Parenthesized directions stay out of the script.

The CLI and MCP server default to `~/.insta-reel-pipeline/data`. Set `REEL_PIPELINE_DATA_DIR` or pass `--data-dir data` **before** a command to change this and Studio's discovery folder. The editor listens on 127.0.0.1. Keep it on a trusted computer. Stop it when you're done. Keep private scripts, recordings and outputs in the ignored `data/` directory. Files you download elsewhere and data you give an AI host are outside that protection.

## Profile analysis and AI assistance

The [MCP setup guide](llms-install.md) covers local and GitHub installs. To create a script, ask your host to use `draft_reel`, `plan_reel` and `render_reel`. The AI host writes the creative brief. The local editor can also work entirely from a script you supply.

For profile research, collect public reel URLs and visible counts, run `prepare_profile`, inspect recordings with your multimodal host, then use `save_reel_analysis` and `generate_profile_report`. The [sample scorecard](examples/sample_report.md) shows median results, missing data and tests to try. Public counts cannot supply private watch time or sends.

```sh
uv run insta-reel-pipeline --data-dir data manifest my_handle https://www.instagram.com/reel/SHORTCODE/
uv run insta-reel-pipeline --data-dir data batch data/videos/my_handle/reels_manifest.json
uv run insta-reel-pipeline --data-dir data summarize my_handle
uv run insta-reel-pipeline --data-dir data aggregate my_handle
uv run insta-reel-pipeline --data-dir data report my_handle
```

Replace the example handle and shortcode. Download only material you have permission to access. Keep reference downloads separate from footage for an edit.

## Development

Python 3.11+ · `uv run --locked pytest -q` runs the offline suite, including real FFmpeg encodes with synthetic inputs. See [LICENSE](LICENSE) for the MIT license.
