const fs = require("fs");
const path = require("path");
const PlusEta = require("../web/eta.js");

const root = path.join(__dirname, "..");
const corridor = JSON.parse(fs.readFileSync(path.join(root, "corridor.json"), "utf8"));
const calendar = JSON.parse(fs.readFileSync(path.join(root, "calendar.json"), "utf8"));

function live(kind) {
  return JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", `live_${kind}.json`), "utf8"));
}

function estimate(kind, extra) {
  return PlusEta.estimateTrip(
    Object.assign(
      {
        corridor,
        calendar,
        live: live(kind),
        profiles: { segments: {} },
        direction: "south",
        destination: "city",
        now: "2026-12-22T08:00:00+08:00",
        departAt: "2026-12-22T08:00:00+08:00",
      },
      extra || {}
    )
  );
}

function assert(cond, msg) {
  if (!cond) {
    throw new Error(msg);
  }
}

const free = estimate("free");
assert(free.predictedSeconds > 2 * 3600, "free-flow trip should still be a long corridor drive");
assert(free.snapshotSeconds > 0, "snapshot ETA missing");
assert(free.entry === "seremban" || free.entry === "senawang", "entry comparison missing");

const jam = estimate("jam_ahead");
assert(jam.predictedSeconds > free.predictedSeconds, "jam ahead should increase predicted duration");
assert(jam.jamCount >= 1, "jam ahead should detect jammed segments");
assert(
  jam.predictedSeconds >= jam.snapshotSeconds - 60,
  "predicted ETA should not ignore a jam already ahead"
);

const festive = estimate("festive", {
  now: "2026-12-25T17:30:00+08:00",
  departAt: "2026-12-25T17:30:00+08:00",
});
assert(
  festive.predictedSeconds > free.predictedSeconds,
  "Christmas outbound evening should be slower than a normal weekday morning"
);
assert(
  festive.calendarLabels.some((l) => /Christmas/i.test(l)),
  "festive calendar label missing"
);

const missing = estimate("missing");
assert(missing.predictedSeconds > 2 * 3600, "missing live data should still fall back to a corridor estimate");
assert(missing.confidence < free.confidence, "missing live data should lower confidence");

const plusEarly = estimate("plus_before_tomtom");
const ayer = plusEarly.segments.find((s) => s.fromId === "ayer_keroh" && s.toId === "jasin");
const ayerFree = free.segments.find((s) => s.fromId === "ayer_keroh" && s.toId === "jasin");
assert(ayer && ayerFree, "Ayer Keroh segment missing");
assert(
  ayer.predictedSeconds > ayerFree.predictedSeconds,
  "PLUS jam before TomTom slowdown should still add delay"
);

const both = estimate("both_agree");
assert(both.confidence >= plusEarly.confidence, "agreement between PLUS and TomTom should not reduce confidence");
assert(both.predictedSeconds > free.predictedSeconds, "agreed jam should add delay");

const selesai = estimate("selesai");
const ayerClear = selesai.segments.find((s) => s.fromId === "ayer_keroh" && s.toId === "jasin");
assert(
  ayerClear.predictedSeconds < ayer.predictedSeconds,
  "selesai / lancar should drop the extra PLUS incident delay"
);

const ciq = estimate("free", { destination: "ciq" });
assert(ciq.predictedSeconds > free.predictedSeconds, "CIQ last mile should add queue delay");

const later = estimate("free", {
  departAt: "2026-12-22T12:00:00+08:00",
});
assert(later.leaveLater === true, "leave-later flag missing");

const north = estimate("free", { direction: "north" });
assert(north.segments[0].fromId === "jb_city" || north.segments[0].fromId === "ciq", "northbound should start in JB");

console.log("eta_cases ok");
