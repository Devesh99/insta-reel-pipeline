"""The creator path should work offline, including the files a human actually opens."""

import io
import json
import time
import zipfile
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from insta_reel_pipeline.cli import main
from insta_reel_pipeline.planner import build_plan, retime_plan
from insta_reel_pipeline.recipes import example, parse_recipe
from insta_reel_pipeline.webapp import create_app


def test_storyboard_and_alternate_card():
    a = build_plan(example())
    b = build_plan(dict(example(), variant="B"))
    assert a["hook"] != b["hook"] and b["brief"]["hook"] == a["hook"]
    assert a["captions"] == b["captions"]
    assert 31 <= a["duration_s"] <= 42
    assert a["hook_end_s"] == 4.5
    assert a["shots"][-1]["kind"] == "hold"
    assert all(p["end"] == q["start"] for p, q in zip(a["shots"], a["shots"][1:]))
    assert all(1 <= len(c["text"].split()) <= 4 and len(c["text"]) <= 28 for c in a["captions"])
    turn = next(s for s in a["shots"] if s["kind"] == "eye")
    assert turn["start"] == next(w["start"] for w in a["words"] if w["word"] == "And")


def test_recorded_silence_and_timestamps():
    plan = build_plan({"script": "First thought. Next thought."})
    updated = retime_plan(plan, 6, pauses=[(0, .5), (2.5, 4)])
    assert updated["words"][0]["start"] == .5
    assert updated["words"][2]["start"] == 4
    raw = {"segments": [{"words": [{"word": " Only.", "start": .2, "end": 1.2}]}]}
    aligned = build_plan({"script": "Only."}, words=raw)
    assert aligned["timing"] == "aligned"
    assert aligned["captions"] == [{"start": .2, "end": 1.2, "text": "only."}]
    with pytest.raises(ValueError):
        build_plan(example(), words=[{"word": "Bad", "start": 1, "end": .5}])


def test_recipe_stage_directions_are_silent():
    brief, = parse_recipe("""### Script 1 — Home (Letters)
- **Opening Card:** A lamp remains lit.
- **Spoken Script:**
  > *"I came back.*
  > *(eye-contact beat)*
  > *Someone was waiting."*
- **Pinned Comment:** *"Who do you miss?"*
""")
    assert brief["series"] == "Letters"
    assert brief["script"] == "I came back. Someone was waiting."
    assert brief["pivot"] == "Someone was waiting."
    assert brief["question"] == "Who do you miss?"


def test_cli_kit_and_no_overwrite(tmp_path, capsys):
    target = tmp_path / "kit.zip"
    args = ["plan", "--demo", "--variant", "B", "-o", str(target)]
    main(args)
    assert json.loads(capsys.readouterr().out)["variant"] == "B"
    with zipfile.ZipFile(target) as kit:
        assert kit.testzip() is None
        assert build_plan(json.loads(kit.read("brief.json")))["variant"] == "B"
    with pytest.raises(SystemExit):
        main(args)


def test_browser_studio_and_privacy(tmp_path):
    private = tmp_path / "take.txt"
    private.write_text("A story from the kitchen.", encoding="utf-8")
    with TestClient(create_app([private]), base_url="http://127.0.0.1:4567") as client:
        assert client.get("/").status_code == 200
        for name in ("studio.js", "studio.css", "mark.svg", "portrait.svg", "night.svg"):
            assert client.get("/" + name).is_success
        assert client.get("/take.txt").status_code == 404
        assert client.get("/api/start", headers={"Host": "example.net"}).status_code == 403
        assert client.post("/api/plan", json={}, headers={"Origin": "https://example.net"}).status_code == 403
        assert client.post("/api/plan", json={"script": ""}).status_code == 400
        start = client.get("/api/start")
        assert start.headers["cache-control"] == "no-store"
        assert start.json()["examples"][0]["script"] == private.read_text()
        data = dict(example(), title="<script>alert(1)</script>")
        response = client.post("/api/kit", json=data)
        with zipfile.ZipFile(io.BytesIO(response.content)) as kit:
            assert b"<script>" not in kit.read("shoot.html")
            assert b"-->" in kit.read("captions.srt")
        assert client.post("/api/render", files={"source": ("bad.mov", b"")}).status_code == 400


def test_browser_render_job_and_download(monkeypatch):
    def fake_render(plan, source, output, broll, **kwargs):
        assert source.read_bytes() == b"test" and source.name == "take.mp4"
        assert [clip.read_bytes() for clip in broll] == [b"one", b"two"]
        Path(output).write_bytes(b"local movie")
        return {"plan": plan, "warnings": []}

    monkeypatch.setattr("insta_reel_pipeline.render.render_reel", fake_render)
    with TestClient(create_app(), base_url="http://localhost:5555") as client:
        response = client.post("/api/render", data={"brief": json.dumps(example()), "preview": "true"},
                               files=[("source", ("../bad.mp4", b"test")), ("broll", ("a.jpg", b"one")),
                                      ("broll", ("b.mov", b"two"))])
        assert response.status_code == 202
        for _ in range(100):
            job = client.get("/api/jobs/" + response.json()["id"]).json()
            if job["status"] in {"done", "error"}:
                break
            time.sleep(.01)
        assert job["status"] == "done"
        assert client.get(job["url"], headers={"Range": "bytes=0-4"}).content == b"local"
        assert client.get(job["kit_url"]).content.startswith(b"PK")
