(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.PlusEta = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const SHOCKWAVE_KMH = 18;
  const LIVE_TRUST_HOURS = 2.4;
  const JAM_PERSIST_HOURS = 1.35;
  const BOTTLENECKS = new Set([
    "ayer_keroh",
    "yong_peng_u",
    "yong_peng_s",
    "kulai",
    "senai_north",
    "skudai_toll",
    "skudai",
    "kempas",
  ]);

  function nodeMap(corridor) {
    const map = {};
    corridor.nodes.forEach((n) => {
      map[n.id] = n;
    });
    return map;
  }

  function haversineKm(a, b) {
    const toRad = (d) => (d * Math.PI) / 180;
    const dLat = toRad(b.lat - a.lat);
    const dLon = toRad(b.lon - a.lon);
    const lat1 = toRad(a.lat);
    const lat2 = toRad(b.lat);
    const h =
      Math.sin(dLat / 2) ** 2 +
      Math.cos(lat1) * Math.cos(lat2) * Math.sin(dLon / 2) ** 2;
    return 6371 * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(1 - h));
  }

  function localParts(date) {
    const fmt = new Intl.DateTimeFormat("en-GB", {
      timeZone: "Asia/Kuala_Lumpur",
      weekday: "short",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    });
    const parts = {};
    fmt.formatToParts(date).forEach((p) => {
      parts[p.type] = p.value;
    });
    const isoDate = `${parts.year}-${parts.month}-${parts.day}`;
    const weekdayMap = { Sun: 0, Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6 };
    return {
      isoDate,
      weekday: weekdayMap[parts.weekday],
      hour: Number(parts.hour),
      minute: Number(parts.minute),
    };
  }

  function inRange(isoDate, from, to) {
    return isoDate >= from && isoDate <= to;
  }

  function calendarContext(calendar, date, direction) {
    const local = localParts(date);
    const holidays = new Set(calendar.publicHolidays || []);
    const school = (calendar.schoolHolidayRanges || []).some((r) =>
      inRange(local.isoDate, r.from, r.to)
    );
    const festive = (calendar.festiveWindows || []).find((w) =>
      inRange(local.isoDate, w.from, w.to)
    );
    const weekend = local.weekday === 0 || local.weekday === 6;
    const holiday = holidays.has(local.isoDate);
    const m = calendar.multipliers || {};
    let multiplier = 1;
    const labels = [];

    if (festive) {
      const outboundSouth = festive.kind === "outbound" && direction === "south";
      const returnNorth = festive.kind === "return" && direction === "north";
      if (outboundSouth || returnNorth) {
        multiplier *=
          festive.kind === "outbound"
            ? m.festiveOutboundSouthbound || 1.38
            : m.festiveReturnNorthbound || 1.38;
      } else {
        multiplier *= m.festiveOpposite || 1.12;
      }
      labels.push(festive.label);
      if (holiday) labels.push("Public holiday");
      if (school) labels.push("School holiday");
      if (weekend) labels.push("Weekend");
    } else {
      if (weekend) {
        multiplier *= m.weekend || 1.08;
        labels.push("Weekend");
      }
      if (holiday) {
        multiplier *= m.publicHoliday || 1.15;
        labels.push("Public holiday");
      }
      if (school) {
        multiplier *= m.schoolHoliday || 1.1;
        labels.push("School holiday");
      }
    }

    const peak =
      !weekend &&
      !holiday &&
      ((local.hour >= 7 && local.hour <= 9) || (local.hour >= 17 && local.hour <= 20));
    if (peak && direction === "south" && local.hour >= 17) {
      multiplier *= m.weekdayPeakJb || 1.12;
      labels.push("Evening peak toward JB");
    }
    if (local.weekday === 5 && direction === "south" && local.hour >= 16) {
      multiplier *= m.fridaySouthboundEvening || 1.22;
      labels.push("Friday southbound");
    }
    if (local.weekday === 0 && direction === "north" && local.hour >= 15) {
      multiplier *= m.sundayNorthboundEvening || 1.22;
      labels.push("Sunday return");
    }

    return { multiplier, labels, local, festive, weekend, holiday, school };
  }

  function routeNodeIds(corridor, direction, destination, entry) {
    const highway = corridor.highwaySouthbound.slice();
    const dest = destination === "ciq" ? "ciq" : "jb_city";
    if (direction === "south") {
      if (entry === "senawang") {
        return ["panchor"].concat(highway.slice(highway.indexOf("senawang")), [dest]);
      }
      return ["panchor"].concat(highway, [dest]);
    }
    const northHighway = highway.slice().reverse();
    if (entry === "senawang") {
      const cut = northHighway.indexOf("senawang");
      return [dest, "pandan"].concat(northHighway.slice(1, cut + 1), ["panchor"]);
    }
    return [dest, "pandan"].concat(northHighway.slice(1), ["panchor"]);
  }

  function segmentKind(fromNode, toNode) {
    if (fromNode.kind === "origin" || toNode.kind === "origin") return "first_mile";
    if (fromNode.kind === "destination" || toNode.kind === "destination") return "last_mile";
    if (fromNode.kind === "plaza" || toNode.kind === "plaza") return "plaza";
    return "highway";
  }

  function freeFlowSeconds(corridor, fromNode, toNode, liveLeg) {
    if (liveLeg && liveLeg.freeFlowSeconds) return liveLeg.freeFlowSeconds;
    if (liveLeg && liveLeg.lengthMeters) {
      const kind = segmentKind(fromNode, toNode);
      const speed = corridor.speedLimitsKmh[kind] || corridor.speedLimitsKmh.highway_default;
      return (liveLeg.lengthMeters / 1000 / speed) * 3600;
    }
    let km;
    if (fromNode.km != null && toNode.km != null) {
      km = Math.abs(fromNode.km - toNode.km);
    } else {
      km = haversineKm(fromNode, toNode) * 1.25;
    }
    const kind = segmentKind(fromNode, toNode);
    const speed =
      corridor.speedLimitsKmh[kind] ||
      corridor.speedLimitsKmh.highway_default ||
      110;
    return Math.max(60, (km / speed) * 3600);
  }

  function allLegs(live) {
    const legs = [];
    const routes = (live && live.routes) || {};
    Object.keys(routes).forEach((routeId) => {
      (routes[routeId].legs || []).forEach((leg) => {
        legs.push(Object.assign({ routeId }, leg));
      });
    });
    return legs;
  }

  function findLeg(live, fromId, toId) {
    const legs = allLegs(live);
    const direct = legs.find((l) => l.fromId === fromId && l.toId === toId);
    if (direct) return direct;
    const reverse = legs.find((l) => l.fromId === toId && l.toId === fromId);
    if (reverse) {
      return Object.assign({}, reverse, {
        fromId,
        toId,
        reversedApproximation: true,
      });
    }
    return null;
  }

  function profileSeconds(profiles, fromId, toId, date) {
    if (!profiles || !profiles.segments) return null;
    const local = localParts(date);
    const key = `${fromId}->${toId}|${local.weekday}|${local.hour}`;
    const bucket = profiles.segments[key];
    if (bucket && bucket.avgLiveSeconds) return bucket.avgLiveSeconds;
    if (bucket && bucket.historicSeconds) return bucket.historicSeconds;
    return null;
  }

  function plusForSegment(live, fromId, toId, direction) {
    const id = `${fromId}->${toId}`;
    const reverse = `${toId}->${fromId}`;
    return ((live && live.plusIncidents) || []).filter((inc) => {
      if (!inc.onCorridor) return false;
      if (inc.direction && inc.direction !== (direction === "south" ? "southbound" : "northbound")) {
        return false;
      }
      const ids = inc.segmentIds || [];
      return ids.includes(id) || ids.includes(reverse);
    });
  }

  function plusDelaySeconds(incidents, liveDelay, useLive) {
    let extra = 0;
    let confirmed = false;
    let cleared = false;
    incidents.forEach((inc) => {
      if (inc.cleared || inc.flow === "clear") {
        cleared = true;
        return;
      }
      confirmed = true;
      const tomtomSlow = (liveDelay || 0) > 45;
      if (inc.type === "accident" || inc.type === "closure") {
        extra += tomtomSlow ? 180 : 720;
      } else if (inc.flow === "stopped") {
        extra += tomtomSlow ? 240 : 900;
      } else if (inc.flow === "heavy") {
        extra += tomtomSlow ? 150 : 540;
      } else if (inc.flow === "slow") {
        extra += tomtomSlow ? 60 : 240;
      } else if (inc.type === "roadwork") {
        extra += 180;
      }
      if (tomtomSlow) extra += 90;
    });
    if (cleared && extra === 0) {
      return { extra: 0, confirmed: false, cleared: true };
    }
    if (!useLive) extra *= 0.35;
    return { extra, confirmed, cleared };
  }

  function interchangeDelay(fromNode, toNode, nextLive, cal, useLive) {
    const node = toNode.plaza || toNode.kind === "interchange" || toNode.kind === "plaza" ? toNode : fromNode;
    if (!(node.plaza || node.kind === "plaza" || node.kind === "interchange")) return 0;
    const demand = { high: 80, medium: 40, low: 18 }[node.demand] || 30;
    let delay = demand;
    if (node.plaza || node.kind === "plaza") delay *= 1.45;
    if (BOTTLENECKS.has(node.id)) delay *= 1.55;
    delay *= Math.min(cal.multiplier, 1.35);
    if (!useLive) delay *= 0.7;
    if (useLive && nextLive && nextLive.historicSeconds && nextLive.liveSeconds) {
      const ratio = nextLive.liveSeconds / Math.max(nextLive.historicSeconds, 1);
      if (ratio > 1.15) delay += (ratio - 1) * 180;
    }
    return delay;
  }

  function weatherFactor(live, kind) {
    const weather = (live && live.weather) || {};
    if (!weather.rainAffectingCorridor) return 1;
    if (kind === "last_mile" || kind === "first_mile") return 1.12;
    return 1.08;
  }

  function ciqQueueSeconds(date, calendar, direction) {
    const cal = calendarContext(calendar, date, direction);
    let seconds = 8 * 60;
    if (cal.weekend) seconds = 16 * 60;
    if (!cal.weekend && ((cal.local.hour >= 7 && cal.local.hour <= 9) || (cal.local.hour >= 17 && cal.local.hour <= 21))) {
      seconds = 22 * 60;
    }
    if (cal.local.weekday === 5 && cal.local.hour >= 16) seconds = 32 * 60;
    if (cal.festive) seconds = Math.max(seconds, 40 * 60);
    return seconds;
  }

  function snapshotSecondsForRoute(corridor, live, profiles, ids, nodes, departAt, calendar, direction) {
    let total = 0;
    for (let i = 0; i < ids.length - 1; i += 1) {
      const fromNode = nodes[ids[i]];
      const toNode = nodes[ids[i + 1]];
      const leg = findLeg(live, ids[i], ids[i + 1]);
      const free = freeFlowSeconds(corridor, fromNode, toNode, leg);
      const hist =
        (leg && leg.historicSeconds) ||
        profileSeconds(profiles, ids[i], ids[i + 1], departAt) ||
        free * calendarContext(calendar, departAt, direction).multiplier;
      total += (leg && leg.liveSeconds) || hist;
    }
    return total;
  }

  function detectJams(segments) {
    return segments
      .map((seg, index) => {
        const live = seg.liveSeconds || seg.nowSeconds;
        const free = seg.freeFlowSeconds || 1;
        const speed =
          seg.lengthKm && live ? (seg.lengthKm / live) * 3600 : null;
        const plusJam = (seg.plusIncidents || []).some(
          (inc) =>
            !inc.cleared &&
            (inc.flow === "heavy" ||
              inc.flow === "stopped" ||
              inc.type === "accident" ||
              inc.type === "closure")
        );
        const jammed = live / free >= 1.35 || (speed != null && speed < 45) || plusJam;
        return jammed
          ? {
              index,
              delaySeconds: Math.max(0, live - free),
              lengthKm: seg.lengthKm || 4,
              km: seg.km,
            }
          : null;
      })
      .filter(Boolean);
  }

  function shockwaveExtra(index, hoursFromDepart, segments, jams) {
    let extra = 0;
    jams.forEach((jam) => {
      if (jam.index <= index) return;
      const current = segments[index];
      if ((current.liveSeconds || 0) / Math.max(current.freeFlowSeconds, 1) >= 1.35) return;
      let distKm = 0;
      for (let i = index; i < jam.index; i += 1) distKm += segments[i].lengthKm || 4;
      const hoursToMeet = distKm / SHOCKWAVE_KMH;
      if (hoursFromDepart + 0.05 >= hoursToMeet * 0.35) {
        const persist = Math.exp(-hoursFromDepart / 2.2);
        extra += jam.delaySeconds * 0.45 * persist;
      }
    });
    return extra;
  }

  function lengthKm(fromNode, toNode, leg) {
    if (leg && leg.lengthMeters) return leg.lengthMeters / 1000;
    if (fromNode.km != null && toNode.km != null) return Math.abs(fromNode.km - toNode.km);
    return haversineKm(fromNode, toNode) * 1.25;
  }

  function estimatePath(options) {
    const {
      corridor,
      calendar,
      live,
      profiles,
      direction,
      destination,
      entry,
      departAt,
      now,
    } = options;
    const nodes = nodeMap(corridor);
    const ids = routeNodeIds(corridor, direction, destination, entry);
    const leaveLater = departAt.getTime() - now.getTime() > 15 * 60 * 1000;
    const liveOk = !!(live && live.sources && live.sources.tomtom && (live.sources.tomtom.ok || live.routes && Object.keys(live.routes).length));
    const useLive = liveOk && !leaveLater;
    const snapshotSeconds = snapshotSecondsForRoute(
      corridor,
      live,
      profiles,
      ids,
      nodes,
      now,
      calendar,
      direction
    );

    const preview = [];
    for (let i = 0; i < ids.length - 1; i += 1) {
      const fromNode = nodes[ids[i]];
      const toNode = nodes[ids[i + 1]];
      const leg = findLeg(live, ids[i], ids[i + 1]);
      const free = freeFlowSeconds(corridor, fromNode, toNode, leg);
      preview.push({
        fromId: ids[i],
        toId: ids[i + 1],
        liveSeconds: leg && leg.liveSeconds,
        freeFlowSeconds: free,
        lengthKm: lengthKm(fromNode, toNode, leg),
        km: toNode.km,
        plusIncidents: plusForSegment(live, ids[i], ids[i + 1], direction),
        nowSeconds: (leg && leg.liveSeconds) || free,
      });
    }
    const jams = useLive ? detectJams(preview) : [];

    let t = new Date(departAt.getTime());
    const segments = [];
    let confidence = 0.42;
    if (live && live.sources && live.sources.tomtom && live.sources.tomtom.ok) confidence += 0.28;
    else if (live && live.routes && Object.keys(live.routes).length) confidence += 0.12;
    if (live && live.sources && live.sources.plus && live.sources.plus.ok) confidence += 0.12;
    if (leaveLater) confidence -= 0.08;
    if (live && live.updatedAt) {
      const ageMin = (now.getTime() - new Date(live.updatedAt).getTime()) / 60000;
      if (ageMin > 30) confidence -= 0.1;
      if (ageMin > 120) confidence -= 0.12;
    } else {
      confidence -= 0.1;
    }

    for (let i = 0; i < ids.length - 1; i += 1) {
      const fromNode = nodes[ids[i]];
      const toNode = nodes[ids[i + 1]];
      const kind = segmentKind(fromNode, toNode);
      const leg = findLeg(live, ids[i], ids[i + 1]);
      const nextLeg = i + 1 < ids.length - 1 ? findLeg(live, ids[i + 1], ids[i + 2]) : null;
      const free = freeFlowSeconds(corridor, fromNode, toNode, leg);
      const arrival = new Date(t.getTime());
      const cal = calendarContext(calendar, arrival, direction);
      const hoursFromDepart = (arrival.getTime() - departAt.getTime()) / 3600000;
      const historic =
        (leg && leg.historicSeconds) ||
        profileSeconds(profiles, ids[i], ids[i + 1], arrival) ||
        free * cal.multiplier;
      const liveSeconds = leg && leg.liveSeconds;
      const liveDelay = (leg && leg.delaySeconds) || Math.max(0, (liveSeconds || historic) - free);

      let predicted;
      if (useLive && liveSeconds) {
        const trust = Math.max(0.18, Math.min(1, 1 - hoursFromDepart / LIVE_TRUST_HOURS));
        predicted = trust * liveSeconds + (1 - trust) * historic;
        if (liveDelay > 60) {
          const residual = liveDelay * Math.exp(-hoursFromDepart / JAM_PERSIST_HOURS);
          predicted = Math.max(predicted, historic * 0.92 + residual * 0.55);
        }
      } else if (leg && (leg.historicSeconds || leg.liveSeconds)) {
        const nowMult = Math.max(calendarContext(calendar, now, direction).multiplier, 1);
        predicted = historic * (leaveLater ? cal.multiplier / nowMult : 1);
      } else {
        predicted = free * cal.multiplier;
      }

      const plus = plusForSegment(live, ids[i], ids[i + 1], direction);
      const plusMix = plusDelaySeconds(plus, liveDelay, useLive);
      predicted += plusMix.extra;
      if (plusMix.confirmed) confidence += 0.015;
      if (plusMix.confirmed && liveDelay > 45) confidence += 0.01;

      predicted += shockwaveExtra(i, hoursFromDepart, preview, jams);
      predicted += interchangeDelay(fromNode, toNode, nextLeg, cal, useLive);
      predicted *= weatherFactor(live, kind);

      if (destination === "ciq" && kind === "last_mile") {
        predicted += ciqQueueSeconds(arrival, calendar, direction);
      }

      const nowSeconds = liveSeconds || historic;
      segments.push({
        fromId: ids[i],
        toId: ids[i + 1],
        fromName: fromNode.name,
        toName: toNode.name,
        kind,
        km: toNode.km,
        arriveAt: arrival.toISOString(),
        nowSeconds,
        predictedSeconds: predicted,
        liveKmh:
          liveSeconds && lengthKm(fromNode, toNode, leg)
            ? (lengthKm(fromNode, toNode, leg) / liveSeconds) * 3600
            : null,
        delayRatio: predicted / Math.max(free, 1),
        plusIncidents: plus,
        notes: [],
      });
      if (plus.length) {
        segments[segments.length - 1].notes.push(
          plus.map((p) => p.text).join(" | ")
        );
      }
      if (BOTTLENECKS.has(toNode.id) || toNode.plaza) {
        segments[segments.length - 1].notes.push("Interchange / plaza inflow");
      }
      t = new Date(t.getTime() + predicted * 1000);
    }

    const predictedSeconds = (t.getTime() - departAt.getTime()) / 1000;
    confidence = Math.max(0.2, Math.min(0.95, confidence));
    const calDepart = calendarContext(calendar, departAt, direction);

    return {
      direction,
      destination,
      entry,
      entryName: nodes[entry] ? nodes[entry].name : entry,
      departAt: departAt.toISOString(),
      arriveAt: t.toISOString(),
      predictedSeconds,
      snapshotSeconds,
      extraVsSnapshotSeconds: predictedSeconds - snapshotSeconds,
      confidence,
      leaveLater,
      calendarLabels: calDepart.labels,
      calendarMultiplier: calDepart.multiplier,
      segments,
      jamCount: jams.length,
    };
  }

  function estimateTrip(options) {
    const direction = options.direction || "south";
    const destination = options.destination || "city";
    const now = options.now ? new Date(options.now) : new Date();
    const departAt = options.departAt ? new Date(options.departAt) : new Date(now.getTime());
    const entries = ["seremban", "senawang"];
    const paths = entries.map((entry) =>
      estimatePath(
        Object.assign({}, options, {
          direction,
          destination,
          entry,
          departAt,
          now,
        })
      )
    );
    paths.sort((a, b) => a.predictedSeconds - b.predictedSeconds);
    const best = paths[0];
    best.alternatives = paths.map((p) => ({
      entry: p.entry,
      entryName: p.entryName,
      predictedSeconds: p.predictedSeconds,
      snapshotSeconds: p.snapshotSeconds,
    }));
    return best;
  }

  function formatDuration(seconds) {
    const total = Math.max(0, Math.round(seconds / 60));
    const h = Math.floor(total / 60);
    const m = total % 60;
    if (h <= 0) return `${m} min`;
    return `${h} h ${m} min`;
  }

  function formatClock(iso) {
    return new Date(iso).toLocaleTimeString("en-MY", {
      timeZone: "Asia/Kuala_Lumpur",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  return {
    estimateTrip,
    estimatePath,
    calendarContext,
    routeNodeIds,
    formatDuration,
    formatClock,
    findLeg,
    plusForSegment,
  };
});
