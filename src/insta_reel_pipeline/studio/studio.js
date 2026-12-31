"use strict";

const byId = id => document.getElementById(id);
const all = selector => Array.from(document.querySelectorAll(selector));
const clamp = (value, min = 0, max = 1) => Math.min(max, Math.max(min, value));
const clock = seconds => Math.floor(seconds / 60) + ":" + String(Math.floor(seconds % 60)).padStart(2, "0");
const count = (n, unit) => n + " " + unit + (n === 1 ? "" : "s");
const isSmall = matchMedia("(max-width: 800px)");

function element(tag, text, className) {
  const item = document.createElement(tag);
  if (text != null) item.textContent = text;
  if (className) item.className = className;
  return item;
}

function icon(id) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", "#" + id);
  svg.setAttribute("aria-hidden", "true");
  svg.append(use);
  return svg;
}

function message(id, text) {
  byId(id).textContent = text || "";
  byId(id).hidden = !text;
}

let toastTimer;
function notify(text) {
  clearTimeout(toastTimer);
  message("toast", text);
  toastTimer = setTimeout(() => message("toast"), 3300);
}

async function request(path, data) {
  const options = { cache: "no-store" };
  if (data) {
    options.method = "POST";
    if (data instanceof FormData) {
      options.body = data;
    } else {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(data);
    }
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error("Can’t reach Reel Studio. Keep the local server running and try again.");
  }
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    throw new Error(result.error || "Request failed (" + response.status + "). Please try again.");
  }
  return path === "/api/kit" ? response.blob() : response.json();
}

function saveBlob(blob, name) {
  const link = element("a");
  link.href = URL.createObjectURL(blob);
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}

// Scripts live in this page until the creator explicitly saves a file.
const fields = ["title", "hook", "alt_hook", "script", "question", "pivot", "series"];
let variant = "A", page = "write", plan = null, dirty = false;
let mediaAvailable = false, rendering = false, downloading = false;
let revision = 0, planTimer;

function brief() {
  const inputs = Object.fromEntries(fields.map(id => [id, byId(id).value.trim()]));
  return {
    ...inputs, variant, wpm: Number(byId("wpm").value),
    series_italic: byId("series_italic").value === "true",
    visuals: byId("visuals").value.split("\n").map(line => line.trim()).filter(Boolean),
    focus_y: Number(byId("focus_y").value) / 100,
  };
}

function controls() {
  for (const id of ["review", "practice", "seek", "playPause", "nextShot"]) {
    byId(id).disabled = !plan;
  }
  byId("kit").disabled = !plan || downloading;
  for (const id of ["new", "projects", "title"]) byId(id).disabled = rendering;
  for (const id of ["write", "mediaFields"]) byId(id).inert = rendering;
  document.querySelector("#shots details").inert = rendering;
  const action = byId("next");
  action.disabled = !plan || rendering || (page === "export" && !mediaAvailable);
  const label = page === "write" ? "Plan shots" : page === "shots" ? "Add footage" :
    !source ? "Choose video" : draft() ? "Render draft" : "Render HD";
  action.querySelector("span").textContent = rendering ? "Rendering…" : label;
}

function navigate(id, focus = false) {
  page = id;
  for (const tab of all('[role="tab"]')) {
    const selected = tab.getAttribute("aria-controls") === id;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
    byId(tab.getAttribute("aria-controls")).hidden = !selected;
    if (selected && focus) tab.focus({ preventScroll: true });
  }
  document.querySelector(".editor").scrollTop = 0;
  if (focus && isSmall.matches) document.querySelector("nav").scrollIntoView();
  if (id !== "export") showStoryboard();
  controls();
}

for (const tab of all('[role="tab"]')) {
  tab.onclick = () => navigate(tab.getAttribute("aria-controls"));
  tab.onkeydown = event => {
    const ids = ["write", "shots", "export"];
    const index = ids.indexOf(page);
    const target = { ArrowRight: (index + 1) % 3, ArrowLeft: (index + 2) % 3, Home: 0, End: 2 }[event.key];
    if (target != null) {
      event.preventDefault();
      navigate(ids[target], true);
    }
  };
}
byId("next").onclick = () => {
  if (page === "write") navigate("shots", true);
  else if (page === "shots") navigate("export", true);
  else if (!source) byId("source").click();
  else render();
};
for (const close of all(".close")) close.onclick = () => close.closest("dialog").close();

function selectCard(which) {
  variant = which;
  byId("cardA").setAttribute("aria-pressed", String(which === "A"));
  byId("cardB").setAttribute("aria-pressed", String(which === "B"));
  byId("hook").hidden = which !== "A";
  byId("alt_hook").hidden = which !== "B";
  byId("hookLabel").htmlFor = which === "A" ? "hook" : "alt_hook";
  byId("hookTip").textContent = which === "A"
    ? "Switch A/B to try a second hook on screen."
    : "Only the card changes. Keep the same spoken take.";
}

for (const which of ["A", "B"]) byId("card" + which).onclick = () => {
  if (which === variant) return;
  selectCard(which);
  byId(byId("hookLabel").htmlFor).focus();
  update(true, true);
};

function loadScript(item, confirmChange = true) {
  if (confirmChange && (dirty || source || clips.length || !byId("result").hidden) &&
      !confirm("Replace this draft and detach any files? Save your work first if you need it later.")) return;
  pause();
  clearMedia();
  byId("projectDialog").close();
  for (const id of fields) byId(id).value = item[id] ?? "";
  byId("wpm").value = item.wpm ?? 165;
  byId("series_italic").value = String(item.series_italic === true);
  byId("visuals").value = (item.visuals ?? []).join("\n");
  byId("focus_y").value = Math.round((item.focus_y ?? .32) * 100);
  selectCard(item.variant === "B" ? "B" : "A");
  byId("compareForm").reset();
  byId("comparison").replaceChildren();
  for (const details of all("details")) details.open = false;
  dirty = false;
  navigate("write");
  update(false, true);
  if (!item.script) byId("script").focus();
}

byId("new").onclick = () => loadScript({});
byId("projects").onclick = () => {
  pause();
  message("loadError");
  byId("projectDialog").showModal();
};
byId("save").onclick = () => {
  saveBlob(new Blob([JSON.stringify(brief(), null, 2)], { type: "application/json" }), "brief.json");
  dirty = false;
};
byId("import").onclick = () => byId("briefFile").click();
byId("briefFile").onchange = async event => {
  const file = event.target.files[0];
  if (!file) return;
  event.target.value = "";
  try {
    if (file.size > 65536) throw new Error("Choose a brief.json under 64 KB.");
    const data = JSON.parse(await file.text());
    const item = data?.brief ?? data;
    if (typeof item?.script !== "string") throw new Error("Open the brief.json inside your shoot kit.");
    await request("/api/plan", item);
    loadScript(item);
  } catch (error) {
    message("loadError", error instanceof SyntaxError ? "Choose a valid JSON file." : error.message);
  }
};
byId("kit").onclick = async () => {
  const savedRevision = revision;
  downloading = true;
  controls();
  try {
    const zip = await request("/api/kit", brief());
    saveBlob(zip, "shoot-kit.zip");
    if (revision === savedRevision) dirty = false;
  } catch (error) {
    notify(error.message);
  } finally {
    downloading = false;
    controls();
  }
};
window.addEventListener("beforeunload", event => {
  if (dirty || rendering) {
    event.preventDefault();
    event.returnValue = true;
  }
});

function update(edited = true, restart = false) {
  pause();
  showStoryboard();
  if (edited) {
    dirty = true;
    markPrevious();
  }
  if (restart) time = 0;
  clearTimeout(planTimer);
  const current = ++revision;
  const data = brief();
  byId("title").style.width = Math.max(14, data.title.length + 3) + "ch";
  byId("seriesHint").textContent = data.series;
  byId("eyeValue").textContent = byId("focus_y").value + "%";
  const hook = variant === "A" ? data.hook : data.alt_hook;
  byId("hookCount").textContent = hook ? count(hook.split(/\s+/).length, "word") : "7–14 words";
  plan = null;
  controls();
  if (!data.script) return clearPlan("Write a spoken script to see timing and plan your shots.");
  if (variant === "B" && !hook) return clearPlan("Add a second card or switch back to A.");
  if (!byId("wpm").validity.valid || !data.wpm) return clearPlan("Choose a reading pace of 100–220 words per minute.");
  message("planError");
  // Keep the last frame visible while typing, but never export a stale plan.
  planTimer = setTimeout(async () => {
    try {
      const result = await request("/api/plan", data);
      if (current !== revision) return;
      plan = result;
      byId("stats").textContent = count(plan.word_count, "word") + " · ~" + plan.duration_s.toFixed(1) + "s";
      byId("caption").value = plan.post_caption;
      byId("pinned").value = plan.question;
      displayChecks();
      displayShots();
      controls();
      setTime(time);
    } catch (error) {
      if (current === revision) clearPlan(error.message);
    }
  }, edited ? 160 : 0);
}

function clearPlan(error) {
  message("planError", error);
  for (const id of ["shotList", "checks", "track", "stats", "card", "subtitle", "seriesTitle"]) byId(id).replaceChildren();
  for (const id of ["caption", "pinned"]) byId(id).value = "";
  byId("review").querySelector("span").textContent = "Review script";
  byId("review").removeAttribute("data-level");
  byId("shotCount").textContent = "";
  byId("sceneLabel").textContent = "Untimed";
  byId("card").hidden = true;
  byId("blackout").style.opacity = 0;
  byId("seek").value = 0;
  byId("position").textContent = byId("length").textContent = "0:00";
  time = 0;
}
for (const id of [...fields, "series_italic", "visuals", "wpm", "focus_y"]) {
  byId(id).oninput = () => update(true, ["hook", "alt_hook"].includes(id));
}

function displayChecks() {
  const review = byId("review");
  const warnings = plan.checks.filter(item => item.level === "warn").length;
  const tips = plan.checks.filter(item => item.level === "tip").length;
  review.dataset.level = warnings ? "warn" : tips ? "tip" : "good";
  review.querySelector("span").textContent = warnings ? count(warnings, "check") + " to review" :
    tips ? count(tips, "editing tip") : "Review script";
  const order = { warn: 0, tip: 1, good: 2 };
  const sorted = [...plan.checks].sort((a, b) => order[a.level] - order[b.level]);
  byId("checks").replaceChildren(...sorted.map(check => {
    const row = element("li", null, check.level);
    row.append(element("strong", check.title), element("p", check.message, "hint"));
    return row;
  }));
}
byId("review").onclick = () => byId("checksDialog").showModal();

function shotName(shot, index) {
  if (index === 0) return "Opening";
  return { broll: "B-roll", title: plan.series ? "Series title" : "To camera",
    eye: "Eye contact", close: "Closing line", hold: "Silent hold" }[shot.kind];
}

function displayShots() {
  byId("shotList").replaceChildren();
  byId("track").replaceChildren();
  let slots = 0;
  plan.shots.forEach((shot, index) => {
    const item = element("li");
    const button = element("button");
    const info = element("span");
    const label = shotName(shot, index);
    const start = shot.start.toFixed(1), end = shot.end.toFixed(1);
    info.append(element("strong", label), element("small", start + "–" + end + "s"));
    button.append(info, element("span", shot.label), icon("play"));
    button.onclick = () => {
      if (!plan) return;
      pause();
      showStoryboard();
      setTime(shot.start + Math.min(.32, (shot.end - shot.start) / 2));
      if (isSmall.matches) expand();
    };
    item.append(button);
    byId("shotList").append(item);
    const segment = element("span", null, shot.kind);
    segment.style.flex = String(shot.end - shot.start);
    byId("track").append(segment);
    if (shot.kind === "broll") slots++;
  });
  byId("shotCount").textContent = count(slots, "visual") + " · " + plan.duration_s.toFixed(1) + "s";
  byId("length").textContent = clock(Math.round(plan.duration_s));
  byId("seek").max = plan.duration_s;
  byId("card").textContent = plan.hook;
  byId("seriesTitle").textContent = plan.series;
  byId("seriesTitle").style.fontStyle = plan.series_italic ? "italic" : "normal";
  activeShot = -1;
}

// Storyboarding and rehearsal use the same clock and the planner's exact cues.
let time = 0, activeShot = -1, activeWord = -1, animation = 0, started = 0;
let source = null, clips = [];
const take = byId("take"), cut = byId("cut"), still = byId("still");

function showStoryboard() {
  byId("movie").pause();
  byId("movie").hidden = byId("backToPlan").hidden = true;
  byId("composition").hidden = byId("controls").hidden = byId("guidelines").hidden = false;
  byId("stageLabel").textContent = source ? "Muted storyboard" : "Storyboard preview";
}

function showMovie() {
  pause();
  byId("movie").hidden = byId("backToPlan").hidden = false;
  byId("composition").hidden = byId("controls").hidden = byId("guidelines").hidden = true;
  byId("stageLabel").textContent = byId("resultTitle").textContent;
  if (isSmall.matches) expand();
}
byId("backToPlan").onclick = showStoryboard;
byId("watch").onclick = showMovie;

function expand() {
  const dialog = byId("largeDialog");
  if (dialog.open) return;
  dialog.append(byId("preview"));
  dialog.showModal();
  byId("enlarge").replaceChildren(icon("x"));
  byId("enlarge").setAttribute("aria-label", "Close preview");
  byId("enlarge").title = "Close preview";
  byId("enlarge").focus();
}
byId("enlarge").onclick = () => byId("largeDialog").open ? byId("largeDialog").close() : expand();
byId("largeDialog").onclose = () => {
  byId("previewHome").append(byId("preview"));
  byId("enlarge").replaceChildren(icon("expand"));
  byId("enlarge").setAttribute("aria-label", "Expand preview");
  byId("enlarge").title = "Expand preview";
};
byId("guidelines").onclick = () => {
  byId("guidesOverlay").hidden = !byId("guidesOverlay").hidden;
  byId("guidelines").setAttribute("aria-pressed", String(!byId("guidesOverlay").hidden));
};

function syncVideo(video, seconds) {
  if (video.hidden || !Number.isFinite(video.duration)) return;
  const desired = Math.min(seconds, Math.max(0, video.duration - .035));
  if (Math.abs(video.currentTime - desired) > (animation ? .2 : .025)) video.currentTime = desired;
  if (!animation || seconds >= video.duration || byId("practiceDialog").open) video.pause();
  else if (video.paused) video.play().catch(() => {});
}

function changeShot(index, shot) {
  activeShot = index;
  byId("sceneLabel").textContent = shotName(shot, index);
  all("#shotList button").forEach((item, i) => item.setAttribute("aria-current", String(i === index)));
  all("#track span").forEach((item, i) => item.classList.toggle("active", i === index));
  cut.pause();
  cut.hidden = still.hidden = true;
  if (shot.kind !== "broll") return;
  const slot = plan.shots.slice(0, index).filter(item => item.kind === "broll").length;
  byId("scene").style.backgroundPositionX = (slot % 3) * 50 + "%";
  if (!clips.length) return;
  const clip = clips[slot % clips.length];
  const media = clip.image ? still : cut;
  media.hidden = false;
  if (media.src !== clip.url) media.src = clip.url;
}

function setTime(value) {
  if (!plan) return;
  time = clamp(value, 0, plan.duration_s);
  const index = plan.shots.findIndex(shot => time < shot.end);
  const i = index >= 0 ? index : plan.shots.length - 1;
  const shot = plan.shots[i];
  if (i !== activeShot) changeShot(i, shot);
  const enter = clamp((time - shot.start) / .3);
  const leave = clamp((shot.end - time) / .3);
  const montage = shot.kind === "broll" && (!source || clips.length);
  const opacity = montage ? Math.min(
    !i || plan.shots[i - 1].kind === "broll" ? 1 : enter,
    plan.shots[i + 1]?.kind === "broll" ? 1 : leave
  ) : 0;
  const shift = clamp(.5 - (source ? plan.focus_y : .32), 0, .42) * (.5 - .5 * Math.cos(Math.PI * opacity));
  byId("presenter").style.transform = "translateY(" + (shift * 100) + "%)";
  byId("scene").style.opacity = opacity;
  byId("seriesTitle").style.opacity = shot.kind === "title" ? Math.min(enter, leave) : 0;
  byId("card").hidden = time >= plan.hook_end_s;
  byId("card").style.opacity = clamp((plan.hook_end_s - time) / .3);
  byId("blackout").style.opacity = 1 - clamp((plan.duration_s - time) / .3);
  const subtitle = plan.captions.find(item => item.start <= time && time < item.end)?.text ?? "";
  if (byId("subtitle").textContent !== subtitle) byId("subtitle").textContent = subtitle;
  byId("seek").value = time;
  byId("position").textContent = clock(time);
  syncVideo(take, time);
  syncVideo(cut, time - shot.start);
  if (byId("practiceDialog").open) highlightWord();
}

function playbackButtons(playing) {
  for (const id of ["playPause", "readPause"]) {
    byId(id).replaceChildren(icon(playing ? "pause" : "play"));
    byId(id).setAttribute("aria-label", (playing ? "Pause" : "Play") + (id === "playPause" ? " storyboard" : " rehearsal"));
  }
}
function pause() {
  if (animation) cancelAnimationFrame(animation);
  animation = 0;
  take.pause();
  cut.pause();
  playbackButtons(false);
}
function tick() {
  if (!plan) return pause();
  setTime((performance.now() - started) / 1000);
  if (time >= plan.duration_s) pause();
  else animation = requestAnimationFrame(tick);
}
function togglePlay() {
  if (animation) return pause();
  if (!plan) return;
  if (time >= plan.duration_s) setTime(0);
  started = performance.now() - 1000 * time;
  playbackButtons(true);
  animation = requestAnimationFrame(tick);
}
byId("nextShot").onclick = () => {
  pause();
  setTime(plan.shots[activeShot + 1]?.start ?? 0);
};
byId("playPause").onclick = byId("readPause").onclick = togglePlay;
byId("seek").oninput = byId("readSeek").oninput = event => {
  pause();
  setTime(Number(event.target.value));
};
document.addEventListener("visibilitychange", () => { if (document.hidden) pause(); });

function highlightWord() {
  byId("readSeek").value = time;
  byId("readPosition").textContent = clock(time);
  const index = plan.words.findIndex(item => time < item.end);
  if (index === activeWord) return;
  const box = byId("prompter");
  box.children[activeWord]?.classList.remove("active");
  activeWord = index;
  const word = box.children[index];
  if (!word) return;
  word.classList.add("active");
  box.scrollTop = word.offsetTop - box.offsetTop - (box.clientHeight - word.offsetHeight) / 2;
}
byId("practice").onclick = () => {
  pause();
  byId("prompter").replaceChildren(...plan.words.map(item => element("span", item.word + " ")));
  byId("readLength").textContent = clock(Math.round(plan.duration_s));
  byId("readSeek").max = plan.duration_s;
  byId("practiceDialog").showModal();
  activeWord = -1;
  setTime(0);
  byId("readPause").focus();
};
byId("practiceDialog").onclose = pause;
byId("restart").onclick = () => { pause(); setTime(0); };

// Local files are previewed using object URLs. They are detached on project change.
const videoPattern = /\.(mp4|mov|mkv|webm|m4v)$/i, imagePattern = /\.(jpe?g|png|webp)$/i;
const draft = () => document.querySelector('input[name="quality"]:checked').value === "draft";
function mediaFile(file) {
  return { file, url: URL.createObjectURL(file), image: imagePattern.test(file.name) };
}
function markPrevious() {
  if (!byId("result").hidden) byId("resultTitle").textContent = "Previous export";
}
function mediaChanged() {
  pause();
  showStoryboard();
  markPrevious();
  message("jobStatus");
  activeShot = -1;
  setTime(time);
  controls();
}
function setSource(file) {
  if (file && !videoPattern.test(file.name)) return notify("Choose an MP4, MOV, MKV, WebM or M4V recording.");
  if (source) URL.revokeObjectURL(source.url);
  source = file ? mediaFile(file) : null;
  byId("sourceOptions").hidden = !source;
  byId("sourceName").textContent = source ? file.name : "Add your talking-head video";
  byId("sourceNote").textContent = source ? "The storyboard is muted. Render a draft to check audio and subtitle sync." :
    "MP4, MOV, MKV, WebM or M4V with sound. Up to 2 GB total.";
  take.hidden = !source;
  if (source) take.src = source.url;
  else {
    take.removeAttribute("src");
    take.load();
  }
  time = 0;
  mediaChanged();
}
take.onloadeddata = cut.onloadeddata = () => setTime(time);
take.onerror = () => {
  if (!source) return;
  take.hidden = true;
  byId("sourceNote").textContent = "This browser can’t preview the file. Try a draft render to check the recording.";
};
cut.onerror = still.onerror = event => {
  event.target.hidden = true;
  byId("brollTip").textContent = "The browser couldn’t preview a clip. Render a draft to check it.";
};
function showClips() {
  byId("brollTip").textContent = clips.length
    ? "Clips play in this order, repeating if needed. B-roll sound is muted."
    : "Add videos or photos for the top of the frame. Without them, your take fills the screen.";
  byId("clips").replaceChildren(...clips.map((clip, i) => {
    const row = element("li");
    row.append(element("span", (i + 1) + ". " + clip.file.name));
    for (const delta of [-1, 1, 0]) {
      const button = element("button", null, delta < 0 ? "up" : "");
      const label = delta === 0 ? "Remove" : delta < 0 ? "Move up" : "Move down";
      button.setAttribute("aria-label", label + " " + clip.file.name);
      button.title = label;
      button.append(icon(delta ? "down" : "x"));
      button.disabled = i + delta < 0 || i + delta >= clips.length;
      button.onclick = () => {
        if (delta) [clips[i], clips[i + delta]] = [clips[i + delta], clips[i]];
        else URL.revokeObjectURL(clips.splice(i, 1)[0].url);
        showClips();
      };
      row.append(button);
    }
    return row;
  }));
  mediaChanged();
}
function addFiles(files) {
  if (files.length + clips.length > 24) return notify("Use up to 24 B-roll files.");
  if (files.some(file => !videoPattern.test(file.name) && !imagePattern.test(file.name))) {
    return notify("Choose videos or JPEG, PNG and WebP photos.");
  }
  clips.push(...files.map(mediaFile));
  showClips();
}
function clearMedia() {
  setSource(null);
  for (const clip of clips) URL.revokeObjectURL(clip.url);
  clips = [];
  cut.removeAttribute("src");
  cut.load();
  still.removeAttribute("src");
  showClips();
  byId("words").value = "";
  byId("clearWords").hidden = true;
  byId("trim").checked = true;
  document.querySelector('[value="draft"]').checked = true;
  byId("result").hidden = true;
  byId("movie").removeAttribute("src");
  byId("movie").load();
}

for (const [buttonId, inputId] of [["chooseSource", "source"], ["addClips", "broll"]]) {
  const button = byId(buttonId), input = byId(inputId);
  const choose = files => {
    if (!files.length || rendering) return;
    if (inputId === "source") setSource(files[0]);
    else addFiles(Array.from(files));
  };
  button.onclick = () => input.click();
  input.onchange = () => { choose(input.files); input.value = ""; };
  button.ondragover = event => { event.preventDefault(); button.classList.add("drag"); };
  button.ondragleave = () => button.classList.remove("drag");
  button.ondrop = event => {
    event.preventDefault();
    button.classList.remove("drag");
    choose(event.dataTransfer.files);
  };
}
byId("clearSource").onclick = () => setSource(null);
byId("words").onchange = () => {
  byId("clearWords").hidden = !byId("words").files.length;
  mediaChanged();
};
byId("clearWords").onclick = () => {
  byId("words").value = "";
  byId("clearWords").hidden = true;
  mediaChanged();
};
byId("trim").onchange = mediaChanged;
for (const radio of all('[name="quality"]')) radio.onchange = controls;

function localUrl(path) {
  const url = new URL(path, location.href);
  if (!path || url.origin !== location.origin) throw new Error("Invalid local export URL.");
  return url.href;
}

function displayExport(result, preview) {
  const url = localUrl(result.url);
  byId("movie").src = url;
  byId("downloadMP4").href = url;
  byId("downloadMP4").download = preview ? "draft.mp4" : "reel.mp4";
  byId("downloadKit").hidden = !result.kit_url;
  if (result.kit_url) {
    byId("downloadKit").href = localUrl(result.kit_url);
    byId("downloadKit").download = "timed-kit.zip";
  }
  const duration = result.plan?.duration_s;
  byId("resultTitle").textContent = (preview ? "Draft" : "Full HD") +
    (duration ? " · " + duration.toFixed(1) + "s" : "");
  byId("warnings").replaceChildren(...(result.warnings ?? []).map(text => element("li", text)));
  byId("result").hidden = false;
  message("jobStatus");
  navigate("export");
  byId("result").scrollIntoView({ block: "nearest" });
  showMovie();
}
async function render() {
  if (!source || !plan || rendering) return;
  pause();
  const words = byId("words").files[0];
  const preview = draft();
  const form = new FormData();
  form.set("brief", JSON.stringify(brief()));
  form.set("source", source.file);
  for (const clip of clips) form.append("broll", clip.file);
  if (words) form.set("words", words);
  form.set("preview", String(preview));
  form.set("trim", String(byId("trim").checked));
  rendering = true;
  controls();
  byId("jobStatus").className = "busy";
  message("jobStatus", "Reading local footage…");
  byId("jobStatus").scrollIntoView({ block: "nearest" });
  try {
    const bytes = [source, ...clips].reduce((n, item) => n + item.file.size, words?.size ?? 0);
    if (bytes > 2 * 1024 ** 3) throw new Error("Choose less than 2 GB of footage in total.");
    if (words && words.size > 2 * 1024 ** 2) throw new Error("The word timestamp file must be under 2 MB.");
    const { id } = await request("/api/render", form);
    let failures = 0;
    while (true) {
      await new Promise(resolve => setTimeout(resolve, 1100));
      let result;
      try {
        result = await request("/api/jobs/" + encodeURIComponent(id));
        failures = 0;
      } catch (error) {
        if (++failures >= 3) throw error;
        continue;
      }
      if (result.status === "error") throw new Error(result.error || "Couldn’t render this take.");
      if (result.status === "done") {
        displayExport(result, preview);
        break;
      }
      message("jobStatus", result.status === "queued" ? "Waiting for a render slot…" :
        "Rendering on this computer. Keep this tab open. This can take a few minutes.");
    }
  } catch (error) {
    byId("jobStatus").className = "error";
    message("jobStatus", error.message);
    if (page !== "export") navigate("export");
    byId("jobStatus").scrollIntoView({ block: "nearest" });
  } finally {
    rendering = false;
    controls();
  }
}
for (const button of all("[data-copy]")) button.onclick = async () => {
  const box = byId(button.dataset.copy);
  try {
    await navigator.clipboard.writeText(box.value);
    notify("Copied.");
  } catch {
    box.focus();
    box.select();
    notify("Use your keyboard to copy the selected text.");
  }
};

// Compare recorded Insights. An absent count must not become a zero.
const metrics = [
  ["reach", "Accounts reached", 1, 1, true],
  ["duration_s", "Length (s)", .01, "any", true],
  ["avg_watch_s", "Avg. watch (s)", 0, "any", true],
  ["window_hours", "Age (hours)", .01, "any", false],
  ["likes", "Likes", 0, 1, false],
  ["sends", "Sends", 0, 1, false],
];
for (const key of ["a", "b"]) {
  const group = element("fieldset");
  group.append(element("legend", "Hook " + key.toUpperCase()));
  for (const [name, text, min, step, required] of metrics) {
    const label = element("label", text);
    const input = element("input");
    Object.assign(input, { name: key + name, type: "number", min, step, required });
    if (!required) input.placeholder = "Optional";
    label.append(input);
    group.append(label);
  }
  byId("metrics").append(group);
}
byId("compare").onclick = () => {
  pause();
  byId("movie").pause();
  byId("compareDialog").showModal();
};
byId("compareForm").onsubmit = async event => {
  event.preventDefault();
  const data = new FormData(event.target), body = { a: {}, b: {} };
  for (const key of ["a", "b"]) {
    for (const [name] of metrics) {
      const raw = data.get(key + name);
      if (raw !== "") body[key][name] = Number(raw);
    }
  }
  const box = byId("comparison");
  try {
    const result = await request("/api/compare", body);
    box.replaceChildren(element("p", result.next_step));
    const labels = {
      avg_watch_s: "Average watch (seconds)",
      avg_watch_percentage_points: "Watch time as % of length (points)",
      likes_per_1000_reached: "Likes per 1,000 reached",
      sends_per_1000_reached: "Sends per 1,000 reached",
    };
    box.append(element("h2", "Change from A to B"));
    for (const [name, label] of Object.entries(labels)) {
      const delta = result.delta_b_minus_a[name];
      if (delta == null) continue;
      const row = element("div", null, "row");
      row.append(element("span", label), element("strong", (delta > 0 ? "+" : "") + delta));
      box.append(row);
    }
    for (const text of [...result.warnings, result.interpretation]) box.append(element("p", text, "hint"));
  } catch (error) {
    box.replaceChildren(element("p", error.message, "error"));
  }
  box.scrollIntoView({ block: "nearest" });
};

async function start() {
  try {
    const { examples, media } = await request("/api/start");
    mediaAvailable = media.available;
    if (!media.available) message("renderUnavailable", media.error || "Install FFmpeg to enable video rendering.");
    for (const example of examples) {
      const button = element("button");
      const title = element("span", example.title || "Untitled reel");
      title.append(element("small", example.series));
      button.append(title, icon("arrow"));
      button.onclick = () => loadScript(example);
      byId("examples").append(button);
    }
    if (!dirty) loadScript(examples[0] ?? {}, false);
  } catch (error) {
    message("fatal", error.message);
    controls();
  }
}
start();
