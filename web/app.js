(function () {
  const state = {
    corridor: null,
    calendar: null,
    live: null,
    profiles: { segments: {} },
    direction: "south",
    destination: "city",
    leaveLater: false,
    map: null,
    layer: null,
    refreshing: false,
    cooldownUntil: 0,
  };

  const els = {
    refreshBtn: document.getElementById("refreshBtn"),
    refreshStatus: document.getElementById("refreshStatus"),
    dirSouth: document.getElementById("dirSouth"),
    dirNorth: document.getElementById("dirNorth"),
    destCity: document.getElementById("destCity"),
    destCiq: document.getElementById("destCiq"),
    leaveNow: document.getElementById("leaveNow"),
    leaveLater: document.getElementById("leaveLater"),
    laterWrap: document.getElementById("laterWrap"),
    departAt: document.getElementById("departAt"),
    freshness: document.getElementById("freshness"),
    staleWarn: document.getElementById("staleWarn"),
    predictedEta: document.getElementById("predictedEta"),
    arriveAt: document.getElementById("arriveAt"),
    snapshotCompare: document.getElementById("snapshotCompare"),
    entryChoice: document.getElementById("entryChoice"),
    confidence: document.getElementById("confidence"),
    corridorStrip: document.getElementById("corridorStrip"),
    entryPoints: document.getElementById("entryPoints"),
    segmentList: document.getElementById("segmentList"),
    incidentList: document.getElementById("incidentList"),
    sourceList: document.getElementById("sourceList"),
  };

  function delayBand(seg) {
    const plusHeavy = (seg.plusIncidents || []).some(
      (inc) =>
        !inc.cleared &&
        (inc.flow === "heavy" ||
          inc.flow === "stopped" ||
          inc.type === "accident" ||
          inc.type === "closure")
    );
    const plusSlow = (seg.plusIncidents || []).some(
      (inc) => !inc.cleared && (inc.flow === "slow" || inc.flow === "controlled")
    );
    if (plusHeavy || (seg.liveKmh != null && seg.liveKmh < 50)) {
      return "red";
    }
    if (plusSlow || (seg.liveKmh != null && seg.liveKmh < 80)) {
      return "yellow";
    }
    if (seg.liveKmh == null && seg.delayRatio >= 1.35) {
      return "red";
    }
    if (seg.liveKmh == null && seg.delayRatio >= 1.15) {
      return "yellow";
    }
    if (seg.nowSeconds && seg.predictedSeconds / seg.nowSeconds >= 1.35) {
      return "yellow";
    }
    return "green";
  }

  function delayColor(ratioOrSeg) {
    const band = typeof ratioOrSeg === "object" ? delayBand(ratioOrSeg) : delayBand({ delayRatio: ratioOrSeg, plusIncidents: [] });
    if (band === "green") return "#3db8a0";
    if (band === "yellow") return "#f0b429";
    return "#e36b6b";
  }

  function bandLabel(band) {
    if (band === "red") return "Heavy";
    if (band === "yellow") return "Building";
    return "Flowing";
  }

  function ageLabel(iso) {
    if (!iso) return "No live snapshot yet";
    const mins = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
    if (mins < 1) return "Updated just now";
    if (mins === 1) return "Updated 1 minute ago";
    if (mins < 60) return `Updated ${mins} minutes ago`;
    const hours = Math.round(mins / 60);
    return `Updated ${hours} hour${hours === 1 ? "" : "s"} ago`;
  }

  async function loadJson(path, fallback) {
    try {
      const res = await fetch(path, { cache: "no-store" });
      if (!res.ok) throw new Error(path);
      return await res.json();
    } catch (err) {
      return fallback;
    }
  }

  function departDate() {
    if (!state.leaveLater || !els.departAt.value) return new Date();
    return new Date(els.departAt.value);
  }

  function setActive(group, active) {
    group.forEach((btn) => btn.classList.toggle("active", btn === active));
  }

  function renderMap(result) {
    if (!state.map) {
      state.map = L.map("map", { scrollWheelZoom: false }).setView([2.05, 102.7], 8);
      L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: "&copy; OpenStreetMap",
      }).addTo(state.map);
    }
    if (state.layer) state.layer.remove();
    const nodes = {};
    state.corridor.nodes.forEach((n) => {
      nodes[n.id] = n;
    });
    const group = L.layerGroup();
    result.segments.forEach((seg) => {
      const a = nodes[seg.fromId];
      const b = nodes[seg.toId];
      L.polyline(
        [
          [a.lat, a.lon],
          [b.lat, b.lon],
        ],
        { color: delayColor(seg), weight: 5 }
      ).addTo(group);
      if (a.kind === "interchange" || a.kind === "plaza") {
        L.circleMarker([a.lat, a.lon], {
          radius: 6,
          color: "#fff",
          weight: 1,
          fillColor: delayColor(seg),
          fillOpacity: 1,
        })
          .bindTooltip(`${a.name}: ${bandLabel(delayBand(seg))}`)
          .addTo(group);
      }
    });
    const start = nodes[result.segments[0].fromId];
    const end = nodes[result.segments[result.segments.length - 1].toId];
    L.circleMarker([start.lat, start.lon], { radius: 6, color: "#fff" }).addTo(group);
    L.circleMarker([end.lat, end.lon], { radius: 6, color: "#3db8a0" }).addTo(group);
    group.addTo(state.map);
    state.layer = group;
    const bounds = result.segments.map((seg) => {
      const n = nodes[seg.fromId];
      return [n.lat, n.lon];
    });
    bounds.push([end.lat, end.lon]);
    state.map.fitBounds(bounds, { padding: [18, 18] });
  }

  function render() {
    if (!state.corridor || !state.calendar) return;
    const now = new Date();
    const result = PlusEta.estimateTrip({
      corridor: state.corridor,
      calendar: state.calendar,
      live: state.live || {},
      profiles: state.profiles,
      direction: state.direction,
      destination: state.destination,
      departAt: departDate(),
      now,
    });

    els.predictedEta.textContent = PlusEta.formatDuration(result.predictedSeconds);
    els.arriveAt.textContent = PlusEta.formatClock(result.arriveAt);
    const extra = result.predictedSeconds - result.snapshotSeconds;
    const extraText =
      extra >= 60
        ? `${PlusEta.formatDuration(extra)} longer than the current snapshot`
        : extra <= -60
          ? `${PlusEta.formatDuration(Math.abs(extra))} shorter than the current snapshot`
          : "similar to the current snapshot";
    els.snapshotCompare.textContent = `Snapshot ETA ${PlusEta.formatDuration(
      result.snapshotSeconds
    )} · predicted trip is ${extraText}.`;
    const other = (result.alternatives || []).find((a) => a.entry !== result.entry);
    els.entryChoice.textContent = other
      ? `Faster PLUS entry/exit: ${result.entryName}. Alternative ${other.entryName}: ${PlusEta.formatDuration(
          other.predictedSeconds
        )}.`
      : `Using ${result.entryName}.`;
    els.confidence.textContent = `Confidence ${Math.round(result.confidence * 100)}%${
      result.calendarLabels.length ? " · " + result.calendarLabels.join(", ") : ""
    }${result.leaveLater ? " · leave-later uses historic/calendar profiles" : ""}.`;

    const updated = state.live && state.live.updatedAt;
    els.freshness.textContent = ageLabel(updated);
    const stale = !updated || Date.now() - new Date(updated).getTime() > 30 * 60 * 1000;
    els.staleWarn.classList.toggle("hidden", !stale);

    els.corridorStrip.innerHTML = result.segments
      .map(
        (seg) =>
          `<span title="${seg.fromName} → ${seg.toName}" style="background:${delayColor(seg)}"></span>`
      )
      .join("");

    const entrySegs = result.segments.filter((seg) => {
      const node = state.corridor.nodes.find((n) => n.id === seg.fromId);
      return node && (node.kind === "interchange" || node.kind === "plaza");
    });
    els.entryPoints.innerHTML = entrySegs
      .map((seg) => {
        const band = delayBand(seg);
        const speed = seg.liveKmh ? `${Math.round(seg.liveKmh)} km/h` : "no live speed";
        return `<div class="entry ${band}" title="${seg.fromName} → ${seg.toName}">
          ${seg.fromName}
          <small>${bandLabel(band)} · ${speed}</small>
        </div>`;
      })
      .join("");

    els.segmentList.innerHTML = result.segments
      .map((seg) => {
        const plus = (seg.plusIncidents || [])
          .map((p) => p.text)
          .join(" · ");
        const speed = seg.liveKmh ? `TomTom ${Math.round(seg.liveKmh)} km/h` : "No live speed";
        const band = delayBand(seg);
        return `<article class="seg ${band}">
          <strong>${seg.fromName} → ${seg.toName}</strong>
          <div class="meta">${bandLabel(band)} · Now ${PlusEta.formatDuration(seg.nowSeconds)} · arrive ${PlusEta.formatClock(
            seg.arriveAt
          )} · then ${PlusEta.formatDuration(seg.predictedSeconds)}</div>
          <div class="meta">${speed}${plus ? " · PLUS: " + plus : ""}</div>
        </article>`;
      })
      .join("");

    const incidents = ((state.live && state.live.plusIncidents) || []).filter((i) => i.onCorridor);
    if (!incidents.length) {
      els.incidentList.innerHTML = `<p class="status">No public PLUS incident currently mapped onto Seremban–JB.</p>`;
    } else {
      els.incidentList.innerHTML = incidents
        .map((inc) => {
          const match = result.segments.find((seg) =>
            (seg.plusIncidents || []).some((p) => p.text === inc.text)
          );
          const speed = match && match.liveKmh ? `TomTom ${Math.round(match.liveKmh)} km/h` : "TomTom speed unavailable";
          return `<article class="incident">
            <strong>PLUS: ${inc.type}${inc.kmFrom != null ? " KM " + inc.kmFrom : ""}</strong>
            <div class="meta">${inc.text}</div>
            <div class="meta">${speed}${inc.direction ? " · " + inc.direction : ""} · flow ${inc.flow}</div>
          </article>`;
        })
        .join("");
    }

    const sources = (state.live && state.live.sources) || {};
    const weather = (state.live && state.live.weather) || {};
    const weatherText = weather.rainAffectingCorridor
      ? "MET warning indicates rain or thunderstorms on the corridor states."
      : weather.warnings && weather.warnings.length
        ? weather.warnings.map((w) => w.title).join("; ")
        : "No corridor rain warning in the latest MET snapshot.";
    els.sourceList.innerHTML = `
      <p class="status">${weatherText}</p>
      <p class="status">TomTom: ${sources.tomtom && sources.tomtom.ok ? "live speeds available" : (sources.tomtom && sources.tomtom.error) || "not available"}</p>
      <p class="status">PLUS public reports: ${sources.plus && sources.plus.ok ? (sources.plus.corridorCount || 0) + " on this corridor" : (sources.plus && sources.plus.error) || "not available"}</p>
      <p class="status">Weather: ${sources.weather && sources.weather.ok ? "MET snapshot loaded" : (sources.weather && sources.weather.error) || "not available"}</p>
    `;

    renderMap(result);
  }

  async function loadStatic() {
    state.corridor = await loadJson("data/corridor.json", null);
    state.calendar = await loadJson("data/calendar.json", null);
    state.live = await loadJson("data/live.json", null);
    if (!state.live) state.live = await loadJson("/api/live", {});
    state.profiles = await loadJson("data/profiles.json", { segments: {} });
    if (!state.corridor) {
      els.freshness.textContent = "Corridor data missing. Run the local server so data files can be copied.";
      return;
    }
    render();
  }

  async function refreshLive() {
    if (state.refreshing) return;
    const wait = state.cooldownUntil - Date.now();
    if (wait > 0) {
      els.refreshStatus.textContent = `Wait ${Math.ceil(wait / 1000)}s before another live refresh.`;
      return;
    }
    state.refreshing = true;
    els.refreshBtn.disabled = true;
    els.refreshStatus.textContent = "Refreshing TomTom, public PLUS reports, and MET weather…";
    try {
      const res = await fetch("/api/refresh", { method: "POST" });
      const payload = await res.json();
      if (res.status === 429) {
        state.cooldownUntil = Date.now() + (payload.retryAfterSec || 60) * 1000;
        els.refreshStatus.textContent = `Cooldown active. Try again in ${payload.retryAfterSec || 60}s.`;
        return;
      }
      if (res.status === 409) {
        els.refreshStatus.textContent = "A refresh is already running.";
        return;
      }
      if (!res.ok || !payload.ok) {
        throw new Error(payload.error || "Refresh failed");
      }
      state.live = payload.snapshot;
      state.profiles = await loadJson("data/profiles.json", state.profiles);
      state.cooldownUntil = Date.now() + 60000;
      els.refreshStatus.textContent = "Live snapshot updated. Next refresh available in 60 seconds.";
      render();
    } catch (err) {
      els.refreshStatus.textContent = `Refresh failed: ${err.message}. Showing the last snapshot or historic estimate.`;
    } finally {
      state.refreshing = false;
      els.refreshBtn.disabled = false;
    }
  }

  els.refreshBtn.addEventListener("click", refreshLive);
  els.dirSouth.addEventListener("click", () => {
    state.direction = "south";
    setActive([els.dirSouth, els.dirNorth], els.dirSouth);
    render();
  });
  els.dirNorth.addEventListener("click", () => {
    state.direction = "north";
    setActive([els.dirSouth, els.dirNorth], els.dirNorth);
    render();
  });
  els.destCity.addEventListener("click", () => {
    state.destination = "city";
    setActive([els.destCity, els.destCiq], els.destCity);
    render();
  });
  els.destCiq.addEventListener("click", () => {
    state.destination = "ciq";
    setActive([els.destCity, els.destCiq], els.destCiq);
    render();
  });
  els.leaveNow.addEventListener("click", () => {
    state.leaveLater = false;
    els.laterWrap.classList.add("hidden");
    setActive([els.leaveNow, els.leaveLater], els.leaveNow);
    render();
  });
  els.leaveLater.addEventListener("click", () => {
    state.leaveLater = true;
    els.laterWrap.classList.remove("hidden");
    if (!els.departAt.value) {
      const later = new Date(Date.now() + 2 * 3600000);
      const pad = (n) => String(n).padStart(2, "0");
      els.departAt.value = `${later.getFullYear()}-${pad(later.getMonth() + 1)}-${pad(later.getDate())}T${pad(later.getHours())}:${pad(later.getMinutes())}`;
    }
    setActive([els.leaveNow, els.leaveLater], els.leaveLater);
    render();
  });
  els.departAt.addEventListener("change", render);

  loadStatic();
})();
