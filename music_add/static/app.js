/* Shared Home Hub labels: preserve mounted control artwork and semantics. */
(()=>{
 if(globalThis.HubControlLabels)return;
 globalThis.HubControlLabels={set(control,value){
  if(!control)return;const text=String(value??'');
  const label=control.querySelector?.(':scope>.hub-control-label')||control;
  if(label.textContent!==text)label.textContent=text;
 }};
})();
/* End shared Home Hub labels */
"use strict";
const $ = (id) => document.getElementById(id);
const token = document.querySelector('meta[name="music-token"]').content;
const state = {
  prepared: null,
  start: 0,
  viewStart: 0,
  viewEnd: 0,
  end: 0,
  fadeIn: 0,
  fadeOut: 0,
  mode: "selection",
  saved: false,
  busy: false,
  playlistNames: [],
  recommendedPlaylists: [],
  originalURL: null,
  previewURL: null,
};
const audio = $("audio");
const canvas = $("waveform");
const ctx = canvas.getContext("2d");
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
function showError(error) {
  $("error").textContent = error.message || String(error);
  $("error").hidden = false;
  if (/another copy|already be in|just saved/.test($("error").textContent))
    $("duplicate-control").hidden = false;
}
function clearError() {
  $("error").hidden = true;
}
function busy(value, message = "") {
  state.busy = value;
  document.querySelectorAll(".youtube-use").forEach(button => button.disabled = value || button.dataset.live === "true");
  $("status").hidden = !value;
  $("status-text").textContent = message;
  for (const id of [
    "find",
    "choose-video",
    "save",
    "save-only",
    "play",
    "preview-original",
    "start",
    "end",
    "fade-in",
    "fade-out",
  ])
    $(id).disabled =
      value ||
      (["save", "save-only"].includes(id) &&
        (!state.prepared || state.saved)) ||
      ([
        "play",
        "preview-original",
        "start",
        "end",
        "fade-in",
        "fade-out",
      ].includes(id) &&
        !state.prepared);
}
async function api(path, data, raw = false) {
  const options = { headers: { "X-Music-Token": token } };
  if (data !== undefined) {
    options.method = "POST";
    options.body = raw ? data : JSON.stringify(data);
    if (!raw) options.headers["Content-Type"] = "application/json";
  }
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "Request failed.");
  return result;
}
async function waitJob(job) {
  while (["queued", "working"].includes(job.state)) {
    busy(true, job.message);
    await sleep(250);
    job = await api("/api/jobs/" + job.id);
  }
  if (job.state === "error") {
    const error = new Error(job.error);
    error.job = job;
    throw error;
  }
  return job;
}
async function action(operation) {
  clearError();
  busy(true, "Getting ready…");
  try {
    return await operation();
  } catch (error) {
    showError(error);
    if (error.job?.result?.path) {
      state.saved = true;
      offerDownload(error.job);
      $("success-title").textContent = "MP3 saved. Check the Music import.";
      $("success-detail").textContent =
        "The import may have partly succeeded. Check Music before retrying.";
    }
  } finally {
    busy(false);
  }
}
function media(job, name = "preview.mp3") {
  return (
    "/media/" + job.id + "/" + name + "?token=" + encodeURIComponent(token)
  );
}
function time(value, precise = false) {
  value = Math.max(0, Number(value) || 0);
  value = precise ? Math.round(value * 1000) / 1000 : Math.floor(value);
  let mins = Math.floor(value / 60);
  let secs = value - mins * 60;
  return (
    mins + ":" + secs.toFixed(precise ? 3 : 0).padStart(precise ? 6 : 2, "0")
  );
}
function parseTime(value) {
  const parts = String(value).trim().split(":");
  if (
    !parts.length ||
    parts.length > 3 ||
    parts.some((p) => !/^\d+(\.\d+)?$/.test(p))
  )
    throw new Error("Use seconds, M:SS, or H:MM:SS.");
  if (parts.slice(1).some((p) => Number(p) >= 60))
    throw new Error("Use seconds below 60 after a colon.");
  return parts.reduce((total, p) => total * 60 + Number(p), 0);
}
function genres(names) {
  if (names) $("library-genres").replaceChildren(...names.map(name => new Option(name, name)));
}
function artists(names) {
  if (names) $("library-artists").replaceChildren(...names.map(name => new Option(name, name)));
}
function playlists(names) {
  state.playlistNames = names || [];
  const selected = $("playlist").value;
  const recommended = state.recommendedPlaylists.filter((name) =>
    state.playlistNames.includes(name),
  );
  const ordered = [
    ...recommended,
    ...state.playlistNames.filter((name) => !recommended.includes(name)),
  ];
  $("playlist").replaceChildren(new Option("None · library only", ""));
  for (const name of ordered)
    $("playlist").add(
      new Option(
        name + (recommended.includes(name) ? " · suggested" : ""),
        name,
      ),
    );
  if (names?.includes(selected)) $("playlist").value = selected;
}
function fillTags(tags, recommended = []) {
  state.recommendedPlaylists = recommended;
  for (const field of ["title", "artist", "genre"])
    $(field).value = tags?.[field] || "";
  playlists(state.playlistNames);
}
function stop() {
  audio.pause();
  globalThis.HubControlLabels.set($("play"), "▶");
  $("play").setAttribute("aria-label", "Preview your edit");
  globalThis.HubControlLabels.set($("preview-original"), "Original");
}
function resetPreview() {
  stop();
  state.mode = "selection";
  state.previewURL = null;
  if (
    state.originalURL &&
    audio.src !== new URL(state.originalURL, location.href).href
  )
    audio.src = state.originalURL;
  $("play-mode").textContent = "Your edit";
}
function syncInputs() {
  $("start").value = time(state.start, true);
  $("end").value = time(state.end, true);
  $("fade-in").value = state.fadeIn;
  $("fade-out").value = state.fadeOut;
  draw();
}
function edited() {
  resetPreview();
  syncInputs();
}
function loadPrepared(job, resume = false) {
  const destination = resume && ["#search", "#discover"].includes(location.hash) ? location.hash.slice(1) : "edit";
  state.prepared = job;
  state.saved = false;
  state.start = 0;
  state.end = job.result.scan.duration;
  state.viewStart = 0;
  state.viewEnd = state.end;
  state.fadeIn = 0;
  state.fadeOut = 0;
  state.originalURL = media(job);
  state.previewURL = null;
  state.mode = "selection";
  audio.src = state.originalURL;
  $("workspace").hidden = false;
  location.hash=destination;
  setDiscoveryFocus(job.result.tags || {title: job.result.title});
  $("page-title").textContent = "Edit your song";
  $("audio-editor").hidden = false;
  $("success").hidden = true;
  $("duration-badge").textContent = time(state.end) + " original";
  $("source-title").textContent = job.result.source_name || job.result.title;
  $("ruler-mid").textContent = time(state.end / 2);
  $("ruler-end").textContent = time(state.end);
  playlists(job.result.playlists || state.playlistNames);
  genres(job.result.genres);
  artists(job.result.artists);
  if (job.result.tags) {
    fillTags(job.result.tags, job.result.recommended_playlists || []);
    $("playlist").value = (job.result.recommended_playlists || []).find(name => state.playlistNames.includes(name)) || "";
  }
  if (!$("title").value) $("title").value = job.result.title || "";
  const scan = job.result.scan;
  const hasCut = scan.start > 0 || scan.end < scan.duration;
  $("suggested").hidden = false;
  $("suggested").querySelector("strong").textContent = hasCut
    ? "Suggested cut"
    : "Suggested: keep full audio";
  globalThis.HubControlLabels.set($("apply-suggestion"), hasCut
    ? "Use suggestion ↗"
    : "Keep full audio");
  $("suggestion-text").textContent = hasCut
    ? `Remove ${scan.start.toFixed(2)}s at the start and ${(scan.duration - scan.end).toFixed(2)}s at the end. Listen first—quiet passages may be intentional.`
    : "No edge silence detected. Preview the audio before deciding on manual cuts.";
  $("play-mode").textContent = "Your edit";
  syncInputs();
  busy(false);
  history.replaceState(null, "", location.pathname + "?job=" + encodeURIComponent(job.id) + "#" + destination);
  window.dispatchEvent(new CustomEvent("music:waveform", {detail: job.result.waveform}));
  // The editor screen owns the viewport; leave the surrounding shell stationary.
}
function draw() {
  if (!state.prepared) return;
  const duration = state.prepared.result.scan.duration,
    width = canvas.clientWidth,
    height = canvas.clientHeight,
    ratio = devicePixelRatio || 1;
  if (!width || !height) return;
  const pixelsWide = Math.round(width * ratio), pixelsHigh = Math.round(height * ratio);
  if (canvas.width !== pixelsWide) canvas.width = pixelsWide;
  if (canvas.height !== pixelsHigh) canvas.height = pixelsHigh;
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, width, height);
  const span = state.viewEnd - state.viewStart;
  const left = ((state.start - state.viewStart) / span) * width,
    right = ((state.end - state.viewStart) / span) * width;
  ctx.fillStyle = "#101a3b";
  ctx.fillRect(left, 0, right - left, height);
  const peaks = state.prepared.result.waveform;
  const count = Math.max(1, Math.floor(width / 3));
  const max = Math.max(...peaks, 0.01);
  for (let index = 0; index < count; index++) {
    const from = Math.floor(
        ((state.viewStart + (index / count) * span) / duration) * peaks.length,
      ),
      to = Math.max(
        from + 1,
        Math.floor(
          ((state.viewStart + ((index + 1) / count) * span) / duration) *
            peaks.length,
        ),
      );
    let value = 0;
    for (let i = from; i < to; i++) value = Math.max(value, peaks[i] || 0);
    const bar = Math.max(2, (value / max) * (height * 0.68));
    const x = (index * width) / count;
    ctx.fillStyle = x >= left && x <= right ? "#e9cb59" : "#53618c";
    ctx.fillRect(x, (height - bar) / 2, Math.max(1, width / count - 1.5), bar);
  }
  const fadeLeft = (state.fadeIn / span) * width,
    fadeRight = (state.fadeOut / span) * width;
  ctx.fillStyle = "#ffda1620";
  ctx.strokeStyle = "#ffda16";
  ctx.lineWidth = 1;
  if (fadeLeft > 0) {
    ctx.beginPath();
    ctx.moveTo(left, height);
    ctx.lineTo(left, 0);
    ctx.lineTo(left + fadeLeft, height);
    ctx.closePath();
    ctx.fill();
    ctx.beginPath();
    ctx.moveTo(left, height);
    ctx.lineTo(left + fadeLeft, 0);
    ctx.stroke();
  }
  if (fadeRight > 0) {
    ctx.beginPath();
    ctx.moveTo(right - fadeRight, height);
    ctx.lineTo(right, 0);
    ctx.lineTo(right, height);
    ctx.closePath();
    ctx.fill();
    ctx.beginPath();
    ctx.moveTo(right - fadeRight, 0);
    ctx.lineTo(right, height);
    ctx.stroke();
  }
  $("start-handle").style.left =
    ((state.start - state.viewStart) / span) * 100 + "%";
  $("end-handle").style.left =
    ((state.end - state.viewStart) / span) * 100 + "%";
  for (const [id, value] of [
    ["start-handle", state.start],
    ["end-handle", state.end],
  ]) {
    const handle = $(id);
    handle.hidden = value < state.viewStart || value > state.viewEnd;
    handle.setAttribute("aria-valuemax", duration);
    handle.setAttribute("aria-valuenow", value);
    handle.setAttribute("aria-valuetext", time(value, true));
  }
  $("ruler-start").textContent = time(state.viewStart, span < 10);
  $("ruler-mid").textContent = time(state.viewStart + span / 2, span < 10);
  $("ruler-end").textContent = time(state.viewEnd, span < 10);
  $("zoom-label").textContent =
    span >= duration ? "Full view" : span.toFixed(1) + "s view";
  $("kept-time").textContent = time(state.end - state.start, true);
  updatePlayhead();
}
function updatePlayhead() {
  if (!state.prepared) return;
  const position =
    audio.currentTime + (state.mode === "rendered" ? state.start : 0);
  $("playhead").hidden = position < state.viewStart || position > state.viewEnd;
  $("playhead").style.left =
    Math.max(
      0,
      Math.min(
        100,
        ((position - state.viewStart) / (state.viewEnd - state.viewStart)) *
          100,
      ),
    ) + "%";
  const elapsed =
    state.mode === "rendered"
      ? audio.currentTime
      : state.mode === "original"
        ? position
        : Math.max(
            0,
            Math.min(position - state.start, state.end - state.start),
          );
  $("current-time").textContent = time(elapsed, true);
  $("kept-time").textContent = time(
    state.mode === "original"
      ? state.prepared.result.scan.duration
      : state.end - state.start,
    true,
  );
}
function view(center, span) {
  if (!state.prepared || state.busy) return;
  const duration = state.prepared.result.scan.duration;
  span = Math.max(Math.min(0.5, duration), Math.min(duration, span));
  state.viewStart = Math.max(0, Math.min(duration - span, center - span / 2));
  state.viewEnd = state.viewStart + span;
  draw();
}
$("zoom-all").onclick = () =>
  view(
    state.prepared.result.scan.duration / 2,
    state.prepared.result.scan.duration,
  );
for (const [id, factor] of [
  ["zoom-in", 0.5],
  ["zoom-out", 2],
])
  $(id).onclick = () => {
    const current =
      audio.currentTime + (state.mode === "rendered" ? state.start : 0);
    const center =
      current >= state.viewStart && current <= state.viewEnd
        ? current
        : (state.viewStart + state.viewEnd) / 2;
    view(center, (state.viewEnd - state.viewStart) * factor);
  };
function setBoundary(which, value) {
  if (!state.prepared) return;
  const duration = state.prepared.result.scan.duration;
  if (which === "start")
    state.start = Math.max(0, Math.min(value, state.end - 0.05));
  else state.end = Math.max(state.start + 0.05, Math.min(value, duration));
  if (state.fadeIn + state.fadeOut > state.end - state.start) {
    state.fadeIn = 0;
    state.fadeOut = 0;
  }
  edited();
}
for (const [id, which] of [
  ["start-handle", "start"],
  ["end-handle", "end"],
]) {
  const handle = $(id);
  handle.addEventListener("pointerdown", (event) => {
    if (state.busy) return;
    event.preventDefault();
    handle.setPointerCapture(event.pointerId);
  });
  handle.addEventListener("pointermove", (event) => {
    if (!handle.hasPointerCapture(event.pointerId)) return;
    const rect = $("wave-stage").getBoundingClientRect();
    setBoundary(
      which,
      state.viewStart +
        ((event.clientX - rect.left) / rect.width) *
          (state.viewEnd - state.viewStart),
    );
  });
  handle.addEventListener("pointerup", (event) => {
    if (handle.hasPointerCapture(event.pointerId))
      handle.releasePointerCapture(event.pointerId);
  });
  handle.addEventListener("keydown", (event) => {
    if (!state.prepared || state.busy) return;
    if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) {
      event.preventDefault();
      const delta =
        (event.shiftKey ? 1 : 0.05) * (event.key === "ArrowLeft" ? -1 : 1);
      setBoundary(
        which,
        event.key === "Home"
          ? 0
          : event.key === "End"
            ? state.prepared.result.scan.duration
            : state[which] + delta,
      );
    }
  });
}
canvas.addEventListener("pointerdown", (event) => {
  if (!state.prepared || state.busy) return;
  const rect = canvas.getBoundingClientRect();
  const point =
    state.viewStart +
    ((event.clientX - rect.left) / rect.width) *
      (state.viewEnd - state.viewStart);
  audio.currentTime =
    state.mode === "rendered"
      ? Math.max(0, Math.min(point - state.start, state.end - state.start))
      : state.mode === "original"
        ? point
        : Math.max(state.start, Math.min(point, state.end));
  updatePlayhead();
});
for (const id of ["start", "end"])
  $(id).addEventListener("change", () => {
    try {
      clearError();
      const value = parseTime($(id).value);
      if (
        !state.prepared ||
        value < 0 ||
        value > state.prepared.result.scan.duration ||
        (id === "start" ? value >= state.end : value <= state.start)
      )
        throw new Error("Keep start before end, inside the original duration.");
      setBoundary(id, value);
    } catch (error) {
      showError(error);
      syncInputs();
    }
  });
for (const [id, field] of [
  ["fade-in", "fadeIn"],
  ["fade-out", "fadeOut"],
])
  $(id).addEventListener("change", () => {
    try {
      clearError();
      const value = Number($(id).value),
        other = field === "fadeIn" ? state.fadeOut : state.fadeIn;
      if (
        !Number.isFinite(value) ||
        value < 0 ||
        value + other > state.end - state.start
      )
        throw new Error("Combined fades must fit inside your cut.");
      state[field] = value;
      edited();
    } catch (error) {
      showError(error);
      syncInputs();
    }
  });
$("apply-suggestion").onclick = () => {
  const scan = state.prepared.result.scan;
  state.start = scan.start;
  state.end = scan.end;
  state.fadeIn = state.fadeOut = 0;
  edited();
};
$("keep-all").onclick = () => {
  state.start = 0;
  state.end = state.prepared.result.scan.duration;
  state.fadeIn = state.fadeOut = 0;
  edited();
};
$("play").onclick = async () => {
  if (!state.prepared || state.busy) return;
  clearError();
  try {
    if (!audio.paused && state.mode !== "original") {
      stop();
      return;
    }
    if (
      state.mode === "selection" &&
      (audio.currentTime < state.start || audio.currentTime >= state.end)
    )
      audio.currentTime = state.start;
    if (state.mode === "original") {
      stop();
      state.mode = state.previewURL ? "rendered" : "selection";
      audio.src = state.previewURL || state.originalURL;
      audio.currentTime = state.previewURL ? 0 : state.start;
      $("play-mode").textContent = state.previewURL ? "Your edit" : "Your edit";
    }
    if ((state.fadeIn || state.fadeOut) && !state.previewURL) {
      await renderPreview();
      return;
    }
    if (state.mode === "rendered" && audio.ended) audio.currentTime = 0;
    await audio.play();
    globalThis.HubControlLabels.set($("play"), "Ⅱ");
    $("play").setAttribute("aria-label", "Pause audio");
  } catch (error) {
    showError(error);
  }
};
$("preview-original").onclick = async () => {
  if (state.mode === "original" && !audio.paused) {
    stop();
    return;
  }
  stop();
  state.mode = "original";
  audio.src = state.originalURL;
  $("play-mode").textContent = "Original";
  audio.currentTime = 0;
  try {
    await audio.play();
    globalThis.HubControlLabels.set($("preview-original"), "Pause original");
  } catch (error) {
    showError(error);
  }
};
audio.addEventListener("timeupdate", () => {
  if (
    state.mode === "selection" &&
    audio.currentTime >= state.end &&
    state.end > 0
  )
    stop();
  updatePlayhead();
});
audio.addEventListener("ended", stop);
audio.addEventListener("error", () => {
  if (audio.getAttribute("src"))
    showError(
      new Error(
        "Audio preview could not load. Try loading the waveform again.",
      ),
    );
});
let selectedVideo = null;
function closeVideoPreview() {
  $("preview-player").replaceChildren();
  $("youtube-preview").hidden = true;
  $("search-form").hidden = false;
  $("youtube-results").hidden = !selectedVideo?.lookupId;
  selectedVideo = null;
  window.dispatchEvent(new Event("music:video-preview-end"));
}
function previewVideo(video, lookupId) {
  selectedVideo = {video, lookupId};
  $("search-form").hidden = true;
  $("youtube-results").hidden = true;
  $("youtube-preview").hidden = false;
  $("preview-heading").textContent = video.title || "YouTube preview";
  globalThis.HubControlLabels.set($("preview-back"), "Back to results");
  $("preview-youtube").href = video.url;
  const player = document.createElement("iframe");
  player.title = $("preview-heading").textContent;
  player.allow = "autoplay; encrypted-media; picture-in-picture";
  player.allowFullscreen = true;
  player.referrerPolicy = "strict-origin-when-cross-origin";
  player.src = `https://www.youtube.com/embed/${video.id}?autoplay=1&playsinline=1`;
  window.dispatchEvent(new Event("music:video-preview-start"));
  $("preview-player").replaceChildren(player);
  $("preview-heading").focus({preventScroll: true});
}
$("preview-back").onclick = () => {
  closeVideoPreview();
  ($("youtube-results").hidden ? $("query") : $("youtube-heading")).focus();
};
$("choose-video").onclick = () => {
  if (!selectedVideo || state.busy) return;
  const {video, lookupId} = selectedVideo;
  closeVideoPreview();
  return downloadYouTube(video.id, lookupId);
};
function downloadYouTube(videoId, lookupId = null) {
  if (state.busy) return;
  return action(async () => {
    stop();
    const prepared = await waitJob(await api("/api/prepare", {
      lookup_id: lookupId, video_id: videoId,
    }));
    loadPrepared(prepared);
  });
}
function downloadLink(query) {
  if (state.busy) return;
  try {
    const url = new URL(query);
    const short = url.hostname === "youtu.be";
    if (!["http:", "https:"].includes(url.protocol) ||
        !["youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"].includes(url.hostname))
      throw new Error();
    const id = short ? url.pathname.split("/")[1] :
      /^\/(shorts|embed)\//.test(url.pathname) ? url.pathname.split("/")[2] : url.searchParams.get("v");
    if (!/^[A-Za-z0-9_-]{11}$/.test(id || "")) throw new Error();
    $("youtube-results").hidden = true;
    return downloadYouTube(id);
  } catch {
    showError(new Error("Paste a link to a single YouTube video."));
  }
}
function renderYouTube(result, lookupId) {
  const list = $("youtube-list");
  list.replaceChildren();
  $("youtube-heading").textContent = `${result.videos.length} YouTube results`;
  $("youtube-empty").hidden = result.videos.length > 0;
  for (const video of result.videos) {
    const row = document.createElement("article");
    row.className = "youtube-result";
    row.setAttribute("role", "listitem");
    const image = document.createElement("img");
    image.src = video.thumbnail;
    image.alt = "";
    image.loading = "lazy";
    image.referrerPolicy = "no-referrer";
    image.width = 160; image.height = 90;
    const info = document.createElement("div"); info.className = "youtube-info";
    const title = document.createElement("h3"); title.textContent = video.title;
    const meta = document.createElement("p");
    meta.textContent = [video.channel, video.live ? "Live" : video.duration == null ? "Duration unavailable" : (video.duration >= 3600 ? Math.floor(video.duration / 3600) + ":" + time(video.duration % 3600).padStart(5, "0") : time(video.duration))].filter(Boolean).join(" · ");
    const use = document.createElement("button"); use.type = "button";
    use.className = "youtube-use hub-compact";
    use.dataset.live = String(video.live); use.disabled = state.busy || video.live;
    use.setAttribute("aria-label", `Preview ${video.title}`);
    use.onclick = () => previewVideo(video, lookupId);
    if (video.live) meta.textContent += " · Preview unavailable";
    info.append(title, meta);
    use.append(image, info);
    row.append(use);
    list.append(row);
  }
  $("youtube-results").hidden = false;
  list.scrollTop = 0;
  $("youtube-heading").focus({preventScroll:true});
}
function searchYouTube(query) {
  if (state.busy) return;
  return action(async () => {
    const job = await waitJob(await api("/api/lookup", {query, mode:"youtube"}));
    if ($("query").value.trim() === query) renderYouTube(job.result, job.id);
  });
}
function returnToPicks() {
  $("youtube-results").hidden = true;
  $("query").value = "";
  clearError();
  $("query").focus();
}
$("show-picks").onclick = returnToPicks;
$("query").addEventListener("input", () => {
  if (!$("query").value.trim()) $("youtube-results").hidden = true;
});
$("search-form").onsubmit = (event) => {
  event.preventDefault();
  const query = $("query").value.trim();
  if (/^https?:\/\//i.test(query)) return downloadLink(query);
  return searchYouTube(query);
};
function edits() {
  return {
    prepare_id: state.prepared.id,
    start: state.start,
    end: state.end,
    fade_in: state.fadeIn,
    fade_out: state.fadeOut,
  };
}
async function renderPreview() {
  return action(async () => {
    stop();
    const job = await waitJob(
      await api("/api/render", { ...edits(), preview: true }),
    );
    state.previewURL = media(job);
    state.mode = "rendered";
    audio.src = state.previewURL;
    $("play-mode").textContent = "Your edit";
    await audio.play();
    globalThis.HubControlLabels.set($("play"), "Ⅱ");
    $("play").setAttribute("aria-label", "Pause audio");
  });
}
function offerDownload(job) {
  $("download").hidden = job.result?.imported === true;
  $("download").href = media(job, "final.mp3");
  $("download").setAttribute("download", "");
  $("success").hidden = false;
}
async function save(importMusic) {
  if (!$("details-form").reportValidity()) return;
  action(async () => {
    stop();
    const data = {
      ...edits(),
      import_music: importMusic,
      allow_duplicate: $("allow-duplicate").checked,
      playlist: $("playlist").value,
    };
    for (const field of ["title", "artist", "genre"])
      data[field] = $(field).value;
    const job = await waitJob(await api("/api/render", data));
    state.saved = true;
    setDiscoveryFocus(job.result);
    $("workspace").hidden = true;
    $("page-title").textContent = "Song saved";
    offerDownload(job);
    $("success-title").textContent = job.result.imported
      ? "Added to Music. Right where it belongs."
      : "Your MP3 is ready.";
    $("success-detail").textContent =
      job.result.artist +
      " — " +
      job.result.title +
      " · " +
      job.result.loudness.final.lufs.toFixed(1) +
      " LUFS" +
      (job.result.import_warning
        ? " · " + job.result.import_warning
        : job.result.playlist ? " · " + job.result.playlist : "");
    location.hash="saved";
  });
}
$("details-form").onsubmit = (event) => {
  event.preventDefault();
  save(true);
};
$("save-only").onclick = () => save(false);
$("reset").onclick = () => {
  stop();
  state.prepared = null;
  audio.removeAttribute("src");
  audio.load();
  state.saved = false;
  $("workspace").hidden = true;
  $("success").hidden = true;
  $("details-form").reset();
  $("query").value = "";
  $("youtube-list").replaceChildren();
  $("youtube-empty").hidden = true;
  closeVideoPreview();
  $("youtube-results").hidden = true;
  const url = new URL(location.href);
  url.searchParams.delete("job");
  url.hash = "search";
  history.replaceState(null, "", url);
  window.dispatchEvent(new Event("hashchange"));
  $("query").focus();
};
new ResizeObserver(draw).observe($("wave-stage"));
async function init() {
  const jobId = new URLSearchParams(location.search).get("job");
  if (jobId) {
    await action(async () => {
      const job = await waitJob(await api("/api/jobs/" + jobId));
      if (job.kind !== "prepare")
        throw new Error("This session is not an audio editor.");
      loadPrepared(job, true);
    });
  } else {
    try {
      const job = await api("/api/library", {});
      const timer = setInterval(async () => {
        try {
          const fresh = await api("/api/jobs/" + job.id);
          if (["done", "error"].includes(fresh.state)) {
            clearInterval(timer);
            if (fresh.state === "done") { playlists(fresh.result.playlists); genres(fresh.result.genres); artists(fresh.result.artists); }
          }
        } catch {
          clearInterval(timer);
        }
      }, 800);
    } catch {
      // Discovery loads independently of library metadata.
    }
  }
}
let discoveryRotation = 0;
let discoveryRequest = 0;
let discoveryFocus = null;

let discoveryStale = true;
function setDiscoveryFocus(focus) {
  discoveryFocus = focus;
  discoveryStale = true;
}
function openDiscovery() {

  if (discoveryStale) loadRecommendations(discoveryFocus);
}
function showRecommendations(result) {
  $("discovery-sections").replaceChildren();
  for (const section of result.sections) {
    const column = document.createElement("section");
    column.className = "discovery-column";
    const heading = document.createElement("h3");
    heading.textContent = section.title;
    const description = document.createElement("p");
    description.className = "discovery-description";
    description.textContent = section.description;
    column.append(heading, description);
    for (const song of section.songs) {
      const row = document.createElement("article");
      row.className = "discovery-song";
      const title = document.createElement("strong");
      title.textContent = song.title;
      const artist = document.createElement("span");
      artist.textContent = song.artist;
      const reason = document.createElement("small");
      reason.textContent = song.reason;
      const controls = document.createElement("div");
      controls.className = "discovery-controls";
      const find = document.createElement("button");
      find.type = "button";
      find.className = "hub-utility-tool";
      find.textContent = "Find on YouTube";
      find.onclick = () => {
        if (state.busy) return;
        location.hash = "search";
        const query = [song.artist, song.title].filter(Boolean).join(" ").slice(0, 300);
        $("query").value = query;
        searchYouTube(query);
      };
      controls.append(find);
      if (song.url) {
        const link = document.createElement("a");
        link.href = song.url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = "Listen ↗";
        controls.append(link);
      }
      row.append(title, artist, reason, controls);
      column.append(row);
    }
    for (const message of [section.warning, section.note]) {
      if (!message) continue;
      const note = document.createElement("p");
      note.className = "discovery-note";
      note.textContent = message;
      column.append(note);
    }
    if (section.url) {
      const link = document.createElement("a");
      link.href = section.url;
      link.textContent = "Open playlist ↗";
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      column.append(link);
    }
    $("discovery-sections").append(column);
  }

}
const spotifySources = ["spotify-radar", "spotify-weekly"];
try {
  for (const id of spotifySources) $(id).value = localStorage.getItem(id) || "";
} catch {}
$("spotify-form").onsubmit = event => {
  event.preventDefault();
  try {
    for (const id of spotifySources) localStorage.setItem(id, $(id).value.trim());
  } catch {}
  $("spotify-settings").open = false;
  loadRecommendations(discoveryFocus);
};
async function loadRecommendations(focus = null) {
  discoveryFocus = focus;
  discoveryStale = false;
  const request = ++discoveryRequest;
  $("refresh-picks").disabled = true;
  $("discovery-status").textContent = "Finding a few songs for you…";
  try {
    let job = await api("/api/recommendations", {focus, rotation: discoveryRotation, spotify: spotifySources.map(id => $(id).value.trim())});
    while (["queued", "working"].includes(job.state)) {
      await sleep(700);
      if (request !== discoveryRequest) return;
      job = await api("/api/jobs/" + job.id);
    }
    if (request !== discoveryRequest) return;
    if (job.state === "error") throw new Error(job.error);
    showRecommendations(job.result);
    $("discovery-status").textContent = "";
  } catch {
    if (request === discoveryRequest) $("discovery-status").textContent = "Suggestions are unavailable right now. You can still add music from Search.";
  } finally {
    if (request === discoveryRequest) $("refresh-picks").disabled = false;
  }
}
$("refresh-picks").onclick = () => {
  discoveryRotation++;
  loadRecommendations(discoveryFocus);
};
init();

/* Focused app screens */
(() => {
function createHubScreens(root,entries,{prefix='',initial=entries[0].id,navLabel='Sections',onSelect=()=>{},routing=true}={}){
 const nav=document.createElement('nav');nav.className='screen-nav';nav.setAttribute('aria-label',navLabel);
 const stack=document.createElement('div');stack.className='screen-stack';root.classList.add('screen-host');
 const panels=new Map(),buttons=new Map();let selected=null;
 for(const entry of entries){
  const panel=document.createElement('section');panel.className='app-screen';panel.id='screen-'+prefix.replaceAll('/','-')+entry.id;panel.setAttribute('aria-label',entry.label);panel.tabIndex=0;
  for(const node of entry.nodes.filter(Boolean))panel.append(node);
  const button=document.createElement('button');button.type='button';button.textContent=entry.label;button.setAttribute('aria-controls',panel.id);
  button.onclick=()=>select(entry.id,true);nav.append(button);stack.append(panel);panels.set(entry.id,panel);buttons.set(entry.id,button);
 }
 root.append(stack,nav);
 function current(){let hash=location.hash.slice(1);if(!prefix){if(['trim','details'].includes(hash))hash='edit';else if(hash==='add'||hash==='discover')hash='search';}return hash.startsWith(prefix)?hash.slice(prefix.length).split('/')[0]:null;}
 function select(id,push=false,settled=false){if(!panels.has(id)||buttons.get(id)?.disabled)id=[...buttons].find(([,b])=>!b.disabled&&!b.hidden)?.[0]||initial;
  if(!settled&&selected!==null&&selected!==id&&window.HubTransitionSwap)return window.HubTransitionSwap(()=>select(id,push,true));
  selected=id;
  for(const [key,panel] of panels){panel.hidden=key!==id;buttons.get(key).setAttribute('aria-current',key===id?'page':'false');}
  if(push&&routing&&location.hash!=='#'+prefix+id)location.hash=prefix+id;
  onSelect(id);window.dispatchEvent(new Event('resize'));
 }
 const hash=()=>select(current());if(routing)window.addEventListener('hashchange',hash);
 select(current()||initial);
 return {select,panels,buttons,dispose(){window.removeEventListener('hashchange',hash)}};
}

 const main=document.querySelector('main'),$=id=>document.getElementById(id),workspace=$('workspace'),editor=workspace.querySelector('.editor'),details=workspace.querySelector('.details'),discover=$('discover');
 const intro=main.querySelector('.intro');intro.classList.add('screen-heading');
 const searchNodes=[$('search-form'),$('youtube-results'),$('youtube-preview'),discover],status=$('status'),error=$('error');intro.after(status,error);
 // One persistent song workspace: sourcing, waveform, cut/fades and metadata.
 workspace.classList.add('music-workspace');
 const saveActions=document.createElement('div');saveActions.className='music-save-actions';saveActions.append($('save'),$('save-only'));$('details-form').append(saveActions);
 const zoomTools=editor.querySelector('.wave-tools'),zoomDisclosure=document.createElement('details'),zoomSummary=document.createElement('summary');zoomDisclosure.className='music-zoom';zoomSummary.textContent='Zoom';zoomTools.before(zoomDisclosure);zoomDisclosure.append(zoomSummary,zoomTools);const zoomMedia=matchMedia('(min-width:701px)');zoomDisclosure.open=zoomMedia.matches;zoomMedia.addEventListener('change',()=>zoomDisclosure.open=zoomMedia.matches);
 const screens=createHubScreens(main,[
  {id:'search',label:'Search',nodes:searchNodes},
  {id:'edit',label:'Edit Song',nodes:[workspace]},
  {id:'saved',label:'Saved',nodes:[$('success')]},
 ],{navLabel:'Music screens',onSelect(id){
  main.dataset.musicScreen=id;
  if(id==='search')openDiscovery();
  $('page-title').textContent=({search:'Search',edit:'Edit Song',saved:'Song saved'})[id];
  if(id!=='search'&&selectedVideo)closeVideoPreview();
  if(id!=='edit'&&!audio.paused)stop();
 }});
 const fades=editor.querySelector('.fade-inputs').parentElement;
 const disclosure=document.createElement('details');disclosure.className='music-fades';
 const summary=document.createElement('summary');summary.textContent='Fades';disclosure.append(summary,fades);editor.querySelector('.edit-controls').append(disclosure);
 // Secondary controls remain inline disclosures, never another page.
 const suggested=$('suggested'), suggestionDisclosure=document.createElement('details');suggestionDisclosure.className='music-suggestion';
 const suggestionSummary=document.createElement('summary');suggestionSummary.textContent='Suggested cut';suggested.before(suggestionDisclosure);suggestionDisclosure.append(suggestionSummary,suggested);editor.querySelector('.edit-controls').insertBefore(suggestionDisclosure,disclosure);
 function sync(){
  const prepared=!workspace.hidden,saved=!$('success').hidden;
  main.classList.toggle('music-loaded',prepared);
  const edit=screens.buttons.get('edit'),done=screens.buttons.get('saved');
  edit.hidden=edit.disabled=!prepared;
  done.hidden=done.disabled=!saved;
  main.querySelector(':scope > .screen-nav').hidden=!prepared&&!saved;
  if (!prepared&&location.hash==='#edit') {
   if (!new URLSearchParams(location.search).has('job')) screens.select('search',true);
  }
 }
 const observer=new MutationObserver(sync);
 observer.observe(workspace,{attributes:true,attributeFilter:['hidden']});
 observer.observe($('success'),{attributes:true,attributeFilter:['hidden']});
 sync();

})();
;

/* Shared Home Hub motion: source-backed geometry, clocks and camera response. */
(() => {
 const clamp=(value,min=-1,max=1)=>Math.max(min,Math.min(max,value));
 function axisAngle(input){const x=clamp(input);return Math.abs(x)<=.4?0:30*(x-Math.sign(x)*.4)/.6;}
 function loopFrame(frame,{start,end,loop}){if(frame<start)return start;if(loop==null)return Math.min(frame,end);return frame<end?frame:loop+(frame-end)%(end-loop);}
 function geometry(width,height){const w=width/height*100,c=w-50;return {w,c,outer:`M42 8H${c}A42 42 0 0 1 ${c} 92H24L5 64Z`,hole:`M46 17H${c}A33 33 0 0 1 ${c+4} 82.8V94H${c-1}V68C${c+23} 64 ${c+23} 32 ${c-2} 31V83H28L14 63Z`,counter:`M${c+4} 43V55C${c+12} 53 ${c+12} 45 ${c+4} 43Z`};}
 function keyValue(keys,time){let k=keys[0];for(const next of keys){if(next.time>time)break;k=next;}if(!k)return 0;if(k.kind==='Constant')return k.p0;const t=clamp(k.duration?(time-k.time)/k.duration:1,0,1);if(k.kind==='Linear')return k.p0+(k.p1-k.p0)*t;return (2*t*t*t-3*t*t+1)*k.p0+(t*t*t-2*t*t+t)*k.d0+(-2*t*t*t+3*t*t)*k.p1+(t*t*t-t*t)*k.d1;}
 const api={axisAngle,loopFrame,geometry,keyValue,camera:{pitch:0,yaw:0},target:{pitch:0,yaw:0}};
 api.ringTracks=[[{"kind":"Linear","time":0,"duration":59,"p0":0.149993896484375,"p1":0},{"kind":"Linear","time":59,"duration":59,"p0":0,"p1":0},{"kind":"Linear","time":118,"duration":1,"p0":0,"p1":0.249969482421875},{"kind":"Linear","time":119,"duration":50,"p0":0.249969482421875,"p1":0},{"kind":"Linear","time":169,"duration":49,"p0":0,"p1":0},{"kind":"Linear","time":218,"duration":1,"p0":0,"p1":0.25},{"kind":"Linear","time":219,"duration":50,"p0":0.25,"p1":0},{"kind":"Constant","time":269,"p0":0}],[{"kind":"Linear","time":0,"duration":29,"p0":0.029998779296875,"p1":0},{"kind":"Constant","time":29,"p0":0},{"kind":"Linear","time":60,"duration":50,"p0":0.20831298828125,"p1":0},{"kind":"Linear","time":110,"duration":39,"p0":0,"p1":0},{"kind":"Linear","time":149,"duration":1,"p0":0,"p1":0.249969482421875},{"kind":"Linear","time":150,"duration":60,"p0":0.249969482421875,"p1":0},{"kind":"Linear","time":210,"duration":39,"p0":0,"p1":0},{"kind":"Linear","time":249,"duration":1,"p0":0,"p1":0.249969482421875},{"kind":"Linear","time":250,"duration":60,"p0":0.249969482421875,"p1":0},{"kind":"Constant","time":310,"p0":0}],[{"kind":"Linear","time":0,"duration":59,"p0":0.149993896484375,"p1":0},{"kind":"Constant","time":59,"p0":0},{"kind":"Linear","time":70,"duration":10,"p0":0.041656494140625,"p1":0},{"kind":"Linear","time":80,"duration":40,"p0":0,"p1":0},{"kind":"Linear","time":120,"duration":0,"p0":0,"p1":0.249969482421875},{"kind":"Linear","time":120,"duration":60,"p0":0.249969482421875,"p1":0},{"kind":"Linear","time":180,"duration":38,"p0":0,"p1":0},{"kind":"Linear","time":218,"duration":2,"p0":0,"p1":0.249969482421875},{"kind":"Linear","time":220,"duration":60,"p0":0.249969482421875,"p1":0},{"kind":"Constant","time":280,"p0":0}]];
 globalThis.HubMelee=api;
 if(typeof document==='undefined')return;
 const base=document.currentScript?.src||location.href;api.ringURL=new URL('melee-assets/ring.png',base).href;
 api.rings=(center,groupClass,waveClass)=>`<g class="${groupClass}" transform="translate(${center} 50)">${[0,1,2].map(i=>`<image class="${waveClass}" data-ring="${i}" x="-36" y="-36" width="72" height="72" href="${api.ringURL}"/>`).join('')}</g>`;
 api.setPointer=(x,y)=>{api.target.yaw=axisAngle(x?Math.sign(x)*(.4+.6*Math.abs(clamp(x))):0);api.target.pitch=axisAngle(y?Math.sign(y)*(.4+.6*Math.abs(clamp(y))):0);};
 const reduced=matchMedia('(prefers-reduced-motion: reduce)');let last=performance.now(),cameraFrame=0;
 const pointer=api.setPointer;api.setPointer=(x,y)=>{pointer(x,y);wakeCamera();};
 let previousStage=null,previousTransform='';
 function wakeCamera(){if(!cameraFrame&&!document.hidden){last=performance.now();cameraFrame=requestAnimationFrame(cameraStep);}}
 function cameraStep(now){cameraFrame=0;const dt=Math.min(Math.max((now-last)/1000,.001),.1);last=now;
  for(const axis of ['pitch','yaw']){const target=reduced.matches?0:api.target[axis];api.camera[axis]+=(target-api.camera[axis])*(1-Math.exp(-dt*12));if(Math.abs(api.camera[axis]-target)<.001)api.camera[axis]=target;}
  const stage=window.HubFeatures?.scene()?.root||(document.body.dataset.activeView==='codex'?document.querySelector('#chat'):null)||document.querySelector('#app-content')||document.querySelector('main');
  if(stage){if(!stage.classList.contains('melee-camera-stage'))stage.classList.add('melee-camera-stage');
   let transform='none';
   if(!reduced.matches&&(api.camera.pitch||api.camera.yaw)){const p=api.camera.pitch*Math.PI/180,y=api.camera.yaw*Math.PI/180,cp=Math.cos(p),sp=Math.sin(p),cy=Math.cos(y),sy=Math.sin(y);const matrix=[cy,sy*sp,sy*cp,0,0,cp,-sp,0,-sy,cy*sp,cy*cp,0,0,0,0,1];const distance=stage.clientHeight/(2*Math.tan(41.53899765*Math.PI/360));transform=`perspective(${distance}px) matrix3d(${matrix.join(',')})`;}
   if(stage!==previousStage||transform!==previousTransform){stage.style.setProperty('--menu-camera',transform);previousStage=stage;previousTransform=transform;}
  }
  if(!document.hidden&&['pitch','yaw'].some(axis=>api.camera[axis]!== (reduced.matches?0:api.target[axis])))cameraFrame=requestAnimationFrame(cameraStep);
 }
 window.addEventListener('resize',wakeCamera);window.addEventListener('hashchange',wakeCamera);document.addEventListener('visibilitychange',wakeCamera);reduced.addEventListener('change',wakeCamera);
 wakeCamera();document.body.classList.add('melee-motion-ready');
 const selected=e=>e.matches('.is-selected,[aria-current=page],[aria-current=true],[aria-selected=true],[aria-pressed=true]');
 const motionRoots=new Set([document]);
 api.watchRoot=root=>{motionRoots.add(root);const observer=new MutationObserver(()=>watch());observer.observe(root,{subtree:true,childList:true,attributes:true,attributeFilter:['class','aria-current','aria-selected','aria-pressed']});watch();return ()=>{observer.disconnect();motionRoots.delete(root);for(const a of timelines)if(a.effect?.target?.getRootNode()===root){a.cancel();timelines.delete(a)}}};api.refreshMotion=()=>watch();
 const ringAnimations=new WeakMap(),known=new WeakMap(),epoch=performance.now(),timelines=new Set();
 reduced.addEventListener('change',()=>{for(const a of timelines){if(!a.effect?.target?.isConnected){a.cancel();timelines.delete(a);}else if(reduced.matches)a.pause();else a.play();}});
 function watch(){for(const a of timelines)if(!a.effect?.target?.isConnected){a.cancel();timelines.delete(a);}
 [...motionRoots].flatMap(root=>[...root.querySelectorAll('.feature-card,.hub-control')]).forEach(control=>{
  const was=known.get(control),is=selected(control)&&control.getClientRects().length>0;if(was===undefined||was!==is){known.set(control,is);control.dataset.motionState=is?'selected':'idle';
   if(is&&was===false&&!reduced.matches){const rim=control.querySelector('.continuous-rim,.hc-rim');rim?.animate([{opacity:.65},{opacity:1}],{duration:10/60*1000,easing:'linear'});}
  }
  control.querySelectorAll('[data-ring]').forEach(ring=>{
   if(!is){const old=ringAnimations.get(ring);if(old){old.cancel();timelines.delete(old);ringAnimations.delete(ring);delete ring.dataset.motionBound;}return;}
   if(ring.dataset.motionBound)return;ring.dataset.motionBound='true';const keys=api.ringTracks[Number(ring.dataset.ring)];
   const frames=Array.from({length:201},(_,i)=>{const scale=keyValue(keys,50+i)/.25*2.15;return {offset:i/200,transform:`scale(${Math.max(0,scale)})`,opacity:scale>.005?1:0};});
   const animation=ring.animate(frames,{duration:200/60*1000,iterations:Infinity,easing:'linear'});animation.currentTime=performance.now()-epoch;timelines.add(animation);ringAnimations.set(ring,animation);if(reduced.matches)animation.pause();
  });
 });}
 let pending=false;new MutationObserver(records=>{if(records.every(r=>r.type==='attributes'&&r.attributeName==='data-motion-state'))return;if(!pending){pending=true;requestAnimationFrame(()=>{pending=false;watch();})}}).observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['class','aria-current','aria-selected','aria-pressed']});
 // A panel transition has an explicit exit, entrance, then idle phase.
 const panel=document.querySelector('.menu-preview'),pane=panel?.querySelector('.preview-pane');let transition=0;
 if(panel&&pane){new MutationObserver(()=>{const ticket=++transition;pane.getAnimations().forEach(a=>a.cancel());panel.dataset.motionState='exit';if(reduced.matches){panel.dataset.motionState='idle';return;}
  const exit=pane.animate([{opacity:1},{opacity:0}],{duration:5/60*1000,fill:'forwards'});
  exit.finished.then(()=>{if(ticket!==transition)return;panel.dataset.motionState='enter';exit.cancel();const enter=pane.animate([{opacity:0,translate:'12px 0'},{opacity:1,translate:'0 0'}],{duration:50/60*1000,easing:'cubic-bezier(.18,.8,.25,1)',fill:'both'});enter.finished.then(()=>{if(ticket===transition){panel.dataset.motionState='idle';enter.cancel();}}).catch(()=>{});}).catch(()=>{});
 }).observe(panel,{attributes:true,attributeFilter:['data-feature']});}
 watch();
})();

/* Shared Home Hub menu drag: pointer input, including mobile implicit capture. */
(() => {
 if(window.hubMenuDragInstalled)return;window.hubMenuDragInstalled=true;
 const capture=document.body;
 let drag=null,suppressClick=false;
 const home=()=>capture.dataset.activeView==='home';
 const clamp=value=>Math.max(-1,Math.min(1,value));
 const move=(x,y)=>HubMelee.setPointer(clamp(x),clamp(y));
 function reset(){
  const previous=drag;drag=null;
  capture.classList.remove('menu-dragging');move(0,0);
  if(previous&&capture.hasPointerCapture(previous.id))capture.releasePointerCapture(previous.id);
 }
 document.addEventListener('pointerdown',event=>{
  if(drag||event.isPrimary===false||
     (event.pointerType!=='touch'&&event.button!==0)||
     (event.composedPath?.()[0]||event.target).closest?.('input,textarea,select,button,summary,[contenteditable=true],[role=button],[role=slider],.portfolio-chart,.business-explorer,audio,video'))return;
  suppressClick=false;drag={id:event.pointerId,x:event.clientX,y:event.clientY,moved:false};
 });
 document.addEventListener('pointermove',event=>{
  if(!drag||drag.id!==event.pointerId)return;
  const dx=event.clientX-drag.x,dy=event.clientY-drag.y;
  if(!drag.moved&&Math.hypot(dx,dy)<7)return;
  // Feature pages reserve vertical touch gestures for their lists and forms.
  if(!drag.moved&&!home()&&event.pointerType==='touch'&&Math.abs(dy)>Math.abs(dx)){reset();return;}
  drag.moved=true;capture.classList.add('menu-dragging');
  // A touch starts with implicit capture on its original target. Transferring it
  // emits lostpointercapture there; only loss from our owner cancels the drag.
  if(!capture.hasPointerCapture(event.pointerId))capture.setPointerCapture(event.pointerId);
  if(event.pointerType==='touch'&&event.cancelable)event.preventDefault();
  move(dx/Math.min(230,innerWidth*.5),dy/Math.min(200,innerHeight*.35));
 },{passive:false});
 document.addEventListener('pointerup',event=>{
  if(!drag||drag.id!==event.pointerId)return;
  suppressClick=drag.moved;reset();
 });
 document.addEventListener('pointercancel',event=>{if(drag?.id===event.pointerId)reset();});
 document.addEventListener('lostpointercapture',event=>{
  if(event.target===capture&&drag?.id===event.pointerId)reset();
 });
 document.addEventListener('click',event=>{
  if(suppressClick&&event.detail!==0){event.preventDefault();event.stopImmediatePropagation();suppressClick=false;}
 },true);
 document.addEventListener('dragstart',event=>{if(drag)event.preventDefault();});
 window.addEventListener('blur',reset);window.addEventListener('hashchange',reset);
})();

/* Sibling pages retain their shell; only the changed content is transitioned. */
(()=>{
 if(window.HubFamilyNavigation)return;
 const reduced=matchMedia('(prefers-reduced-motion: reduce)');let active=null,animation=null,epoch=0;
 function swap(root,update){
  const ticket=++epoch;active?.skipTransition();animation?.cancel();
  const commit=()=>{if(ticket===epoch)return update();};
  if(reduced.matches){commit();return Promise.resolve();}
  if(document.startViewTransition){
   const transition=document.startViewTransition(commit);active=transition;
   transition.finished.catch(()=>{}).finally(()=>{if(active===transition)active=null;});
   return transition.updateCallbackDone;
  }
  commit();const body=root.querySelector(':scope > .finance-body');
  if(body?.animate){animation=body.animate([{opacity:.72},{opacity:1}],{duration:120,easing:'ease-out'});animation.finished.catch(()=>{});}
  return Promise.resolve();
 }
 reduced.addEventListener('change',()=>{if(reduced.matches){active?.skipTransition();animation?.cancel();}});
 window.HubFamilyNavigation={swap};
})();

/* One Finance page shell. Page content fills slots; it never owns the outer grid. */
(()=>{
 if(window.HubFinanceShell)return;
 document.querySelectorAll('.finance-tabs>a:not(.hub-return)').forEach(link=>link.classList.add('hub-nav-tab')); 
 function mount(host,{refreshSlot,refreshFeedback,content}={}){
  const existing=host.querySelector(':scope > .finance-body');if(existing&&!content)return existing;
  const source=content||host;
  const body=source.querySelector(':scope > .w,:scope > .wrap')||document.createElement('div');
  if(!body.parentElement)body.append(...source.childNodes);
  body.classList.add('finance-body');
  const header=host.querySelector(':scope > .finance-shell-header')||document.createElement('div');header.className='finance-shell-header';
  const toolbar=header.querySelector(':scope > .finance-toolbar')||document.createElement('div');toolbar.replaceChildren();toolbar.className='finance-toolbar';toolbar.setAttribute('role','group');toolbar.setAttribute('aria-label','Page controls');
  const scope=body.querySelector('#spending-tools,.finance-lookup-controls');
  if(scope){scope.classList.add('finance-scope-controls');toolbar.append(scope);}
  if(refreshSlot){
   // Find this page's form before attaching the persistent slot from the old page.
   const form=body.querySelector('.finance-refresh-form');
   refreshSlot.replaceChildren();refreshFeedback?.replaceChildren();
   if(form){const button=form.querySelector('button');if(button){button.classList.remove('hub-compact','hub-utility-tool');button.classList.add('hub-control');globalThis.HubControlLabels?.set(button,'Refresh');}refreshSlot.append(form);const status=form.querySelector('[role=status]');if(status&&refreshFeedback)refreshFeedback.append(status);}
   toolbar.append(refreshSlot);
  }
  if(toolbar.parentElement!==header)header.append(toolbar);host.classList.add('finance-shell');
  if(existing)existing.replaceWith(body);else host.replaceChildren(header,body);
  return body;
 }
 window.HubFinanceShell={mount};
})();

/* Feature layouts follow their named game screens; business nodes stay in place. */
(()=>{
 if(window.HubScenes)return;
 const visible=e=>!e.closest('[hidden]');
 const active=()=>[...document.querySelectorAll('.app-screen:not([hidden])')].find(visible)||(document.body.dataset.activeView==='codex'?document.querySelector('#chat'):document.querySelector('#app-content')||document.querySelector('main'));
 function resolve(){
  if(document.body.dataset.activeView==='app'&&window.HubFeatures?.scene())return window.HubFeatures.scene();
  const panel=active(),id=panel?.id||'',label=panel?.getAttribute('aria-label')||'';
  if(document.body.dataset.activeView==='home')return {kind:'home',section:'Home Hub',title:'Home Hub',root:document.querySelector('main'),panel};
  if(document.body.classList.contains('endless-page'))return {kind:'character',section:'Endless Online',title:label||'Watch',root:document.querySelector('main'),panel};
  if(document.querySelector('#search-form'))return {kind:'stage',section:'Music',title:document.querySelector('#page-title')?.textContent||label||'Add',root:document.querySelector('main'),panel};
  if(document.querySelector('#app-content'))return {kind:/connections|settings|budget|rules|backups/.test(location.pathname)||/settings|rules/.test(id)?'options':'event',section:'Finances',title:label||panel?.querySelector('h1')?.textContent||(location.pathname.startsWith('/investments')?'Portfolio':location.pathname==='/'?'Progress':'Accounts'),root:document.querySelector('#app-content'),panel};
  if(document.body.dataset.activeView==='style')return {kind:'options',section:'Style',title:'',root:document.querySelector('#style-library'),panel};
  if(document.body.dataset.activeView==='codex')return {kind:'event',section:'Codex',title:'Chats',root:document.querySelector('#chat'),panel};
  return {kind:'options',section:'Home Hub',title:label||'Computer',root:document.querySelector('main'),panel};
 }
 let last='',queued=false,waveform=null,updatePreview=()=>{};const decorated=new WeakSet();
 function refresh(){
  queued=false;if(document.body.dataset.activeView==='app')return resolve();const scene=resolve();document.body.dataset.meleeScene=scene.kind;document.body.dataset.meleeSection=scene.section;
  for(const root of document.querySelectorAll('.melee-scene-root'))if(root!==scene.root||scene.kind==='home')root.classList.remove('melee-scene-root');
  if(scene.section==='Music'){const method=document.querySelector('label[for=search-mode]'),query=document.querySelector('#query-label');if(method&&method.textContent!=='Source')method.textContent='Source';if(query&&query.textContent!=='Search')query.textContent='Search';}
  if(scene.kind==='home'){document.querySelectorAll('.melee-scene-title').forEach(e=>e.hidden=true);return scene;}
  if(!scene.root)return scene;scene.root.classList.add('melee-scene-root');
  if(scene.root.id!=='chat'){
   const headingHost=scene.root.querySelector(':scope>.finance-shell-header')||scene.root;
   let title=headingHost.querySelector(':scope>.melee-scene-title');
   if(!title){title=document.createElement('div');title.className='melee-scene-title';title.setAttribute('aria-hidden','true');const section=document.createElement('span'),name=document.createElement('strong');title.append(section,name);headingHost.prepend(title);}
   title.hidden=false;if(title.firstChild.textContent!==scene.section)title.firstChild.textContent=scene.section;if(title.lastChild.textContent!==scene.title)title.lastChild.textContent=scene.title;
   for(const h of scene.root.querySelectorAll('.intro h1,.app-screen>header h1,.app-screen>h1'))h.classList.add('scene-caption-source');
  }
  for(const nav of document.querySelectorAll('.finance-screen-host>.screen-nav,#session-list'))for(const [index,button] of [...nav.querySelectorAll('button')].entries()){button.classList.add('melee-row');if(!button.hasAttribute('aria-label'))button.setAttribute('aria-label',button.textContent.trim());button.dataset.rowNumber=String(index+1).padStart(2,'0');}
  for(const row of document.querySelectorAll('.mover-row,.account-line,.session-row'))row.classList.add('melee-data-row');
  // Keep the source title/edit controls together; one large preview beside metadata.
  const details=document.querySelector('#screen-details>.details');
  if(details&&!decorated.has(details)){
   decorated.add(details);const figure=document.createElement('figure');figure.className='track-gallery';figure.setAttribute('aria-label','Selected audio');
   const wave=document.createElement('canvas');wave.width=720;wave.height=360;wave.setAttribute('aria-hidden','true');const caption=document.createElement('figcaption'),name=document.createElement('strong'),artist=document.createElement('span');caption.append(name,artist);figure.append(wave,caption);details.prepend(figure);
   const update=()=>{name.textContent=document.querySelector('#title')?.value||'Selected audio';artist.textContent=document.querySelector('#artist')?.value||'';if(waveform?.length){const ctx=wave.getContext('2d'),peak=Math.max(...waveform,.01);ctx.clearRect(0,0,720,360);ctx.fillStyle='#d9bd58';for(let x=0;x<720;x+=2){const start=Math.floor(x/720*waveform.length),end=Math.max(start+1,Math.ceil((x+2)/720*waveform.length));let v=0;for(let i=start;i<end;i++)v=Math.max(v,waveform[i]||0);const h=Math.max(1,v/peak*270);ctx.fillRect(x,180-h/2,1.5,h);}}};
   updatePreview=update;details.addEventListener('input',update);window.addEventListener('hashchange',update);window.addEventListener('music:prepared',update);update();
  }
  const key=scene.kind+':'+scene.title+':'+(scene.panel?.id||'');if(last!==key){last=key;window.dispatchEvent(new CustomEvent('hub:scene',{detail:scene}));}
  return scene;
 }
 const schedule=()=>{if(!queued){queued=true;requestAnimationFrame(refresh);}};
 window.HubScenes={resolve,active,refresh};
 new MutationObserver(records=>{if(records.some(r=>r.type==='attributes'||[...r.addedNodes].some(n=>n.nodeType===1&&(n.matches('.app-screen,.youtube-result,.discovery-column,.session-row')||n.querySelector('.app-screen,.youtube-result,.discovery-column,.session-row')))))schedule();}).observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['hidden']});
 window.addEventListener('hashchange',schedule);window.addEventListener('music:waveform',event=>{waveform=event.detail;updatePreview();});window.addEventListener('music:recommendations',schedule);refresh();
})();

/* Generated by background/build-scene-tracks.py; original HSD samples. */
;window.HubSceneTracks={};

/* Shared Home Hub controls: preserve the control itself, its listeners and text updates. */
(() => {
 if(window.hubControlsInstalled)return;window.hubControlsInstalled=true;
 // A click inside the already-focused panel does not reset :focus-visible
 // in Chrome. Track pointer input separately for the panel outline only.
 let pointerPanel;
 function clearPanelPointerFocus(){
  pointerPanel?.removeAttribute('data-pointer-focused');
  pointerPanel=undefined;
 }
 document.addEventListener('pointerdown',event=>{
  clearPanelPointerFocus();
  pointerPanel=event.target.closest?.('.app-screen');
  pointerPanel?.setAttribute('data-pointer-focused','');
 },true);
 document.addEventListener('keydown',clearPanelPointerFocus,true);
 const selector='button:not(.feature-card):not(.explain-number):not(.sort-column):not(.category-toggle),a.button,a.brand,.app-tabs>a,.codex-toolbar>a,.upload-label';
 let sequence=0;
 const ids=new WeakMap(),artwork=new WeakMap(),labels=new WeakMap();
 function draw(control){
  const height=control.clientHeight,width=control.clientWidth;
  if(!height||!width||control.classList.contains('hub-compact')||control.classList.contains('hub-utility-tool'))return;
  let art=control.querySelector(':scope>.hub-control-art')||artwork.get(control);
  const {w,c,outer,hole,counter}=HubMelee.geometry(width,height);if(w<150)return;
  if(!ids.has(control))ids.set(control,'hub-control-'+(++sequence));
  const id=ids.get(control);
  if(!art){art=document.createElementNS('http://www.w3.org/2000/svg','svg');art.setAttribute('class','hub-control-art');art.setAttribute('aria-hidden','true');art.setAttribute('focusable','false');artwork.set(control,art);}if(art.parentElement!==control)control.prepend(art);
  const key=`${width}:${height}`;if(art.dataset.size===key)return;art.dataset.size=key;
  art.setAttribute('viewBox',`0 0 ${w} 100`);
  art.innerHTML=`<defs><mask id="${id}" maskUnits="userSpaceOnUse" x="-20" y="-20" width="${w+40}" height="140"><rect x="-20" y="-20" width="${w+40}" height="140" fill="white"/><path d="${hole} ${counter}" fill="black"/></mask><linearGradient id="${id}-fade" x1="0" y1="8" x2="0" y2="92" gradientUnits="userSpaceOnUse"><stop stop-color="#99752b" stop-opacity=".1"/><stop offset=".12" stop-color="#99752b"/><stop offset=".88" stop-color="#99752b"/><stop offset="1" stop-color="#99752b" stop-opacity=".1"/></linearGradient></defs><path class="hc-surface" d="${outer}"/><path class="hc-fill" d="M46 17H${c-2}V83H28L14 63Z"/><g mask="url(#${id})"><path class="hc-aura" fill-rule="evenodd" d="${outer} ${hole} ${counter}"/></g><path class="hc-rim" fill="url(#${id}-fade)" fill-rule="evenodd" d="${outer} ${hole} ${counter}"/><circle class="hc-halo" cx="${c}" cy="50" r="35"/>${HubMelee.rings(c,"hc-waves","hc-wave-image")}<path class="hc-glint" d="M28 83L14 63L46 17H${c}"/>`;
  art.querySelector('.hc-rim').style.setProperty('--hc-idle',`url(#${id}-fade)`);
 }
 const resize=new ResizeObserver(entries=>entries.forEach(({target})=>draw(target)));
 function decorate(control){
   if(control.matches('.screen-nav>button,.finance-tabs>a:not(.hub-return)'))control.classList.add('hub-nav-tab');
   if(control.closest('.feature-menu')||control.matches('.account-name-editor>button,.melee-row,.hub-utility-tool,.melee-back'))return;
   if(!control.classList.contains('hub-control')){
    const compact=(control.textContent.trim().length<3||control.matches('.account-name-editor>button,.melee-row,.hub-utility-tool,.melee-back'));
    control.classList.add('hub-control');if(compact)control.classList.add('hub-compact');
    if(/^(kill playtest|stop|delete|remove|cancel)/i.test(control.textContent.trim()))control.classList.add('hub-danger');
    resize.observe(control);
   }
   if(!control.classList.contains('hub-compact')){for(const node of [...control.childNodes]){if(node.nodeType===Node.TEXT_NODE&&node.textContent.trim()){const label=labels.get(control)||document.createElement('span');label.className='hub-control-label';if(label.textContent!==node.textContent)label.textContent=node.textContent;labels.set(control,label);node.replaceWith(label);}}}
   draw(control);
 }
 function scan(){document.querySelectorAll(selector).forEach(decorate);}
 let pending=false;
 new MutationObserver(records=>{
  for(const record of records){
   // Repair legacy whole-control writes before the browser can present a blank frame.
   const control=record.target.closest?.('.hub-control');
   if(control?.isConnected&&!record.target.closest?.('.hub-control-art'))decorate(control);
   for(const node of record.removedNodes){if(node.nodeType===Node.ELEMENT_NODE&&!node.isConnected){if(node.classList.contains('hub-control'))resize.unobserve(node);node.querySelectorAll('.hub-control').forEach(e=>resize.unobserve(e));}}
  }
  if(records.every(r=>r.target.closest?.('.hub-control-art')))return;
  if(!pending){pending=true;requestAnimationFrame(()=>{pending=false;scan()});}
 }).observe(document.body,{childList:true,subtree:true});
 scan();
})();

// Optional local-asset renderer; CSS remains available if graphics initialization fails.
(() => {
 if(document.querySelector('script[data-melee-background]'))return;
 const current=document.currentScript;if(!current)return;
 const script=document.createElement('script');script.src=new URL('melee-background.js',current.src).href;script.dataset.meleeBackground='true';document.head.append(script);
})();

/* Original rigid-mesh sprite adapter. Text and controls remain accessible DOM. */
(()=>{
 let fontReady=0;
 const fitCache=new WeakMap();
 const fit=e=>{
  const title=e.querySelector('.feature-card h2');
  const label=title||e.querySelector(':scope>.hub-control-label');
  if(!label||!e.clientWidth)return;
  const computed=typeof getComputedStyle==='function'?getComputedStyle(e):null;
  const left=parseFloat(computed?.paddingLeft)||0,right=parseFloat(computed?.paddingRight)||0;
  const key=[e.clientWidth,e.clientHeight,label.textContent,fontReady,left,right].join(':');
  if(fitCache.get(e)===key)return;
  const available=Math.max(1,e.clientWidth-e.clientHeight*(title?1.2:1.65)-6);
  const width=label.scrollWidth;
  if(!width)return;
  const scale=Math.min(title ? .96 : 1,available/width);
  e.style.setProperty(title?'--native-label-fit':'--native-control-fit',scale);
  if(!title)e.style.setProperty('--native-control-shift',(-e.clientHeight*.175-(left-right)/2)+'px');
  fitCache.set(e,key);
 };

 const inView=new Set(),visibility=new IntersectionObserver(entries=>{for(const e of entries){if(e.isIntersecting)inView.add(e.target);else inView.delete(e.target);}}),cache=new Map();let cachePixels=0;
 const controls=new Map(),selected=e=>e.matches('.is-selected,[aria-selected=true],[aria-current=page],[aria-current=true],[aria-pressed=true],[aria-expanded=true],.hub-control:hover:not(:disabled),.hub-control:focus-visible');
 let interactionPending=false;
 const resize=new ResizeObserver(entries=>{for(const {target,contentRect}of entries){const s=controls.get(target);if(s){s.w=target.clientWidth;s.h=target.clientHeight;s.frame=-1;fit(target);}}});
 function scan(){for(const [e,s]of controls)if(!e.isConnected||e.matches('.melee-row,.hub-utility-tool,.melee-back')){s.canvas.remove();e.classList?.remove('native-art-ready');resize.unobserve(e);visibility.unobserve(e);inView.delete(e);controls.delete(e);}document.querySelectorAll('.feature-card,.hub-control:not(.hub-compact):not(.melee-row):not(.hub-utility-tool):not(.melee-back)').forEach(e=>{const old=controls.get(e);if(old){if(!old.canvas.isConnected)e.prepend(old.canvas);fit(e);return;}const art=document.createElement('canvas');art.className='native-button-art';art.width=art.height=0;art.setAttribute('aria-hidden','true');e.prepend(art);e.classList?.remove('native-art-ready');controls.set(e,{canvas:art,w:e.clientWidth,h:e.clientHeight,frame:-1});resize.observe(e);visibility.observe(e);fit(e);});}
 const interaction=event=>{const control=event.target?.closest?.('.hub-control,.feature-card');if(controls.has(control))interactionPending=true;};
 for(const type of ['pointerover','pointerout','focusin','focusout','click','keydown'])document.addEventListener?.(type,interaction,true);
 let pending=false;new MutationObserver(records=>{
  for(const record of records){
   if(record.type==='attributes'){if(controls.has(record.target))interactionPending=true;continue;}
   const control=record.target?.closest?.('.hub-control,.feature-card'),state=controls.get(control);
   if(state&&control.isConnected&&!state.canvas.isConnected)control.prepend(state.canvas);
  }
  if(records.length&&records.every(r=>r.type==='attributes'))return;
  if(!pending){pending=true;requestAnimationFrame(()=>{pending=false;scan();});}
 }).observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['aria-expanded','aria-selected','aria-current','aria-pressed','class','disabled']});scan();
 function commit(e,s,active){
  if(s.active!==active){e.setAttribute?.('data-native-selected',String(active));s.active=active;}
  if(!s.painted){e.classList?.add('native-art-ready');s.painted=true;globalThis.HubUIReady?.settle();}
 }
 let last=0;
 const epoch=performance.now(),reduced=matchMedia('(prefers-reduced-motion: reduce)');
 const phone=matchMedia('(max-width: 700px) and (pointer: coarse)');
 function paint(now){requestAnimationFrame(paint);if(!interactionPending&&now-last<1000/(phone.matches?20:30))return;interactionPending=false;last=now;const image=document.body?.dataset.meleePresentation==='fallback'?null:globalThis.HubMelee?.buttonSheet;if(!image||document.hidden)return;const phase=reduced.matches?0:Math.floor((now-epoch)*.06)%50;
  for(const [e,s]of controls){if(!inView.has(e)||!s.w||!s.h)continue;const count=globalThis.HubMelee.buttonFrames||50,active=selected(e),frame=(active?count:0)+(phone.matches&&!active?0:Math.floor(phase*count/50)),dpr=Math.min(devicePixelRatio||1,phone.matches?3:2),w=Math.round(s.w*dpr),h=Math.round(s.h*dpr);if(frame===s.frame&&s.canvas.width===w&&s.canvas.height===h)continue;s.frame=frame;if(s.canvas.width!==w||s.canvas.height!==h){s.canvas.width=w;s.canvas.height=h;}const ctx=s.canvas.getContext('2d',{colorSpace:globalThis.HubMelee.buttonColorSpace||'srgb'});if(!ctx)continue;const key=`${w}:${h}:${frame>=count}`;let cached=cache.get(key);
   if(!cached){const canvas=document.createElement('canvas');canvas.width=w;canvas.height=h;cached={canvas,frame:-1};while(cachePixels+w*h>3000000&&cache.size){const [oldKey,old]=cache.entries().next().value;cache.delete(oldKey);cachePixels-=old.canvas.width*old.canvas.height;old.canvas.width=old.canvas.height=0;}if(w*h<=3000000){cache.set(key,cached);cachePixels+=w*h;}}
   const rc=cached.canvas.getContext('2d',{colorSpace:globalThis.HubMelee.buttonColorSpace||'srgb'});
   if(cached.frame!==frame&&rc)rc.clearRect(0,0,w,h);
   if(cached.frame===frame||(rc&&globalThis.HubMelee.paintButton?.(rc,w,h,frame))){cached.frame=frame;ctx.clearRect(0,0,w,h);ctx.drawImage(cached.canvas,0,0);commit(e,s,active);continue;}
   ctx.clearRect(0,0,w,h);const scale=Math.min(h/150,w/360),left=Math.round(140*scale),right=Math.round(188*scale),mid=w-left-right,y=Math.floor(frame/10)*150,sourceX=frame%10*768;
   ctx.imageSmoothingEnabled=true;ctx.globalCompositeOperation='copy';const slice=(sx,sw,x,width)=>{ctx.save();ctx.beginPath();ctx.rect(x,0,width,h);ctx.clip();ctx.drawImage(image,sourceX+sx,y,sw,150,x,0,width,h);ctx.restore();};slice(0,140,0,left);slice(140,440,left,Math.max(0,mid));slice(580,188,w-right,right);commit(e,s,active);
  }
 }
 document.fonts.ready.then(()=>{fontReady++;for(const e of controls.keys())fit(e);});
 requestAnimationFrame(paint);
})();

/* Character/Stage-style BACK is the only shared return control. */
(()=>{
 if(window.hubBackNavigation)return;window.hubBackNavigation=true;
 let link,host,queued=false;
 const sources=()=>[...document.querySelectorAll('body>header a.brand,.topbar a.brand,.app-tabs>.hub-return,.codex-toolbar>a[aria-label="Home Hub main menu"]')];
 function sync(){
  queued=false;if(document.body.dataset.activeView==='app'){link?.remove();host?.classList.remove('hub-has-back');host=null;return;}const scene=window.HubScenes?.resolve();if(!scene?.root)return;
  const originals=sources();for(const source of originals)source.classList.add('hub-back-source');
  if(scene.kind==='home'){link?.remove();host?.classList.remove('hub-has-back');host=null;return;}
  const codex=document.body.dataset.activeView==='codex';
  const next=codex?document.querySelector('.codex-toolbar'):(scene.root.querySelector(':scope>.finance-shell-header')||scene.root);
  const source=(codex?originals.find(e=>e.closest('.codex-toolbar')):null)||originals[0];if(!next||!source)return;
  if(!link){link=document.createElement('a');link.id='hub-back';link.className='melee-back';link.setAttribute('aria-label','Back to main menu');
   link.innerHTML='<svg class="melee-back-art" viewBox="0 0 140 48" preserveAspectRatio="none" aria-hidden="true"><path class="back-edge" d="M36 2H140V46H3Z"/><path class="back-face" d="M38 5H140V43H9Z"/><path class="back-chevron" d="M29 5H35L7 43H1Z"/></svg><span>BACK</span>';
  }
  link.href=source.href;
  if(host!==next){host?.classList.remove('hub-has-back');host=next;host.classList.add('hub-has-back');host.append(link);}
  else if(link.parentElement!==host)host.append(link);
 }
 const schedule=()=>{if(!queued){queued=true;requestAnimationFrame(sync);}};
 window.addEventListener('hub:scene',schedule);window.addEventListener('hashchange',schedule);window.addEventListener('finance:page-ready',schedule);sync();
})();

/* Shared message composers grow with drafts, then scroll within a bounded height. */
(()=>{
 if(window.HubComposer)return;
 const selector='#chat-input,.llm-form textarea,.chat-prompt textarea';
 const widths=new WeakMap();let queued=false;
 function resize(input){
  if(!input?.isConnected||!input.getClientRects().length)return;
  const style=getComputedStyle(input),border=parseFloat(style.borderTopWidth)+parseFloat(style.borderBottomWidth);
  const minimum=parseFloat(style.minHeight)||64;
  const viewport=window.visualViewport?.height||window.innerHeight;
  const maximum=Math.max(minimum,Math.min(280,viewport*.32));
  const messages=document.getElementById('chat-messages');
  const pinned=messages&&messages.scrollHeight-messages.scrollTop-messages.clientHeight<100;
  const oldHeight=input.style.height;
  input.style.height='0px';
  const natural=input.scrollHeight+border;
  const height=Math.max(minimum,Math.min(maximum,natural));
  input.style.height=height+'px';input.style.overflowY=natural>height+1?'auto':'hidden';
  if(pinned&&oldHeight!==input.style.height)messages.scrollTop=messages.scrollHeight;
 }
 const observer=new ResizeObserver(entries=>{for(const {target,contentRect}of entries){if(widths.get(target)!==contentRect.width){widths.set(target,contentRect.width);resize(target);}}});
 const seen=new WeakSet();
 function refresh(){queued=false;for(const input of document.querySelectorAll(selector)){if(!seen.has(input)){seen.add(input);observer.observe(input);}resize(input);}}
 function schedule(){if(!queued){queued=true;requestAnimationFrame(refresh);}}
 document.addEventListener('input',e=>{if(e.target.matches(selector))resize(e.target);});
 document.addEventListener('reset',schedule);
 window.addEventListener('resize',schedule);window.visualViewport?.addEventListener('resize',schedule);
 window.addEventListener('hub:scene',schedule);window.addEventListener('hashchange',schedule);
 document.fonts?.ready.then(schedule);
 new MutationObserver(records=>{if(records.some(r=>r.type==='attributes'||[...r.addedNodes].some(n=>n.nodeType===1&&(n.matches(selector)||n.querySelector(selector)))))schedule();}).observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['hidden']});
 window.HubComposer={resize};refresh();
})();

/* Navigation never scales/reveals an unfinished page or holds it offscreen. */
(()=>{
 if(window.hubTransitions)return;window.hubTransitions=true;
 const reduced=matchMedia('(prefers-reduced-motion: reduce)'),running=new Set();let previous=null,queued=false,restoring=false,epoch=0;
 const scene=()=>window.HubScenes?.resolve()||{kind:'event',panel:document.querySelector('.app-screen:not([hidden])'),root:document.querySelector('main')};
 const root=()=>scene().panel||scene().root;
 function cancel(){epoch++;for(const animation of running)animation.cancel();running.clear();}
 function enter(){
  const s=scene(),element=s.panel||s.root;
  if(!element||restoring||reduced.matches||s.kind==='home'||document.body.classList.contains('menu-dragging')||document.documentElement?.hasAttribute?.('data-ui-ready')===false||s.root?.classList?.contains('finance-shell')||s.root?.hasAttribute?.('data-content-navigation'))return;
  cancel();const ticket=epoch;
  // Let shared headings, control fitting and responsive layout finish before motion.
  requestAnimationFrame(()=>requestAnimationFrame(()=>{
   if(ticket!==epoch||restoring||reduced.matches||element!==root()||element.isConnected===false)return;
   const animation=element.animate([{opacity:.92},{opacity:1}],{duration:120,easing:'ease-out'});running.add(animation);
   animation.finished.then(()=>{running.delete(animation);animation.cancel();}).catch(()=>running.delete(animation));
  }));
 }
 function changed(){queued=false;const next=root();if(next!==previous){previous=next;enter();}}
 const schedule=()=>{if(!queued){queued=true;requestAnimationFrame(changed);}};
 window.HubTransitionSwap=callback=>{
  const s=scene();cancel();
  if(s.root?.classList?.contains('finance-shell')&&window.HubFamilyNavigation&&!restoring){window.HubFamilyNavigation.swap(s.root,callback);return;}
  callback();window.HubScenes?.refresh();changed();
 };
 new MutationObserver(records=>{if(records.some(r=>r.type==='attributes'||[...r.addedNodes].some(n=>n.nodeType===1&&(n.matches('.app-screen')||n.querySelector('.app-screen')))))schedule();}).observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['hidden']});
 window.addEventListener('hashchange',schedule);window.addEventListener('hub:scene',changed);
 // Restored pages are already laid out. Never replay their entrance animation.
 function restore(){cancel();restoring=true;requestAnimationFrame(()=>{previous=root();restoring=false;});}
 window.addEventListener('pageshow',restore);window.addEventListener('popstate',restore);window.addEventListener('pagehide',cancel);
 reduced.addEventListener('change',()=>{if(reduced.matches)cancel();});
 // Cross-document links use normal browser navigation: keep the old page visible
 // while the destination loads, rather than parking an exit pose on screen.
})();

/* Reveal one settled presentation, including Home's visible native artwork. */
(()=>{
 if(window.HubUIReady)return;
 let revealed=false,fontsReady=false,homeTimer=0,queued=false;
 const root=document.documentElement,body=document.body;
 root.setAttribute('data-ui-controller','');
 function fallback(){
  body.dataset.meleePresentation='fallback';body.dataset.homePresentation='fallback';
  body.classList.remove('melee-native-controls','melee-native-frame','melee-background-ready');
  document.querySelectorAll('.native-art-ready').forEach(e=>e.classList.remove('native-art-ready'));
  window.dispatchEvent(new Event('hub:presentation-fallback'));
 }
 function reveal(){if(revealed)return;revealed=true;clearTimeout(failsafe);root.setAttribute('data-ui-ready','');}
 const home=()=>body.dataset.activeView==='home';
 function homeReady(){
  if(body.dataset.meleePresentation==='fallback'||body.dataset.meleeBackground==='fallback')return true;
  if(body.dataset.meleeBackground!=='ready'||!body.classList.contains('melee-native-frame'))return false;
  if(body.dataset.meleeButtons==='fallback')return true;
  if(body.dataset.meleeButtons!=='ready')return false;
  return [...document.querySelectorAll('.feature-card')].filter(e=>{const r=e.getBoundingClientRect();return r.width&&r.height&&r.bottom>0&&r.top<innerHeight;}).every(e=>e.classList.contains('native-art-ready'));
 }
 function deadline(){if(home()&&!homeReady())fallback();reveal();}
 const failsafe=setTimeout(deadline,2500);
 const laidOut=()=>!document.querySelector('#app-content')||!!document.querySelector('.finance-body')||document.querySelector('.navigation-status')?.dataset.state==='error';
 function settle(){
  if(!home()&&homeTimer){clearTimeout(homeTimer);homeTimer=0;}
  if(home()&&!body.dataset.homePresentation){
   if(!homeTimer)homeTimer=setTimeout(()=>{if(home()&&!homeReady())fallback();settle();},2500);
   if(!homeReady())return;
  }
  if(!fontsReady||!laidOut()||queued)return;
  if(revealed&&(!home()||body.dataset.homePresentation))return;
  queued=true;window.HubScenes?.refresh();
  requestAnimationFrame(()=>requestAnimationFrame(()=>{
   queued=false;if(home()&&!homeReady())return;
   if(home()){body.dataset.homePresentation=body.dataset.meleePresentation==='fallback'||body.dataset.meleeBackground==='fallback'?'fallback':'native';clearTimeout(homeTimer);}
   reveal();
  }));
 }
 const fonts=document.fonts;
 const loaded=fonts?Promise.allSettled([fonts.load('20px MeleeMenu'),fonts.load('16px MeleeSIS')]).then(()=>fonts.ready):Promise.resolve();
 loaded.then(()=>{fontsReady=true;settle();},()=>{fontsReady=true;settle();});
 new MutationObserver(settle).observe(body,{subtree:true,attributes:true,attributeFilter:['class','data-active-view','data-melee-background','data-melee-buttons']});
 window.addEventListener('finance:page-ready',settle);window.addEventListener('hashchange',settle);
 window.addEventListener('pageshow',event=>{if(event.persisted){settle();if(!home()||homeReady())reveal();}});
 window.HubUIReady={settle};
})();
