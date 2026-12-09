const assert = require("assert");
const S = require("../miniapp/sched.js");
let n = 0;
const t = (name, fn) => { try { fn(); n++; } catch (e) { console.error("FAIL:", name, "\n", e.message); process.exitCode = 1; } };
const tp = async (name, fn) => { try { await fn(); n++; } catch (e) { console.error("FAIL:", name, "\n", e.message); process.exitCode = 1; } };

t("fmtDur normal", () => { assert.strictEqual(S.fmtDur(0), "0:00"); assert.strictEqual(S.fmtDur(77.2), "1:17"); assert.strictEqual(S.fmtDur(3723), "1:02:03"); });
t("fmtDur bad values never NaN", () => { for (const v of [NaN, Infinity, -5, undefined, null, "x"]) assert.strictEqual(S.fmtDur(v), "0:00"); });
t("bestDuration prefers real, falls back to server", () => {
  assert.strictEqual(S.bestDuration(77.2, 80), 77.2);
  assert.strictEqual(S.bestDuration(NaN, 133.6), 133.6);
  assert.strictEqual(S.bestDuration(Infinity, 50), 50);
  assert.strictEqual(S.bestDuration(0, 0), 0);
  assert.strictEqual(S.bestDuration(undefined, undefined), 0);
});
const plan = { slots: [
  { id: "m1", position: "mid", marks: [120, 240] }, { id: "m2", position: "mid", marks: [180] },
  { id: "p", position: "pre" }, { id: "e", position: "post" }] };
t("midMarks sorted across slots", () => assert.deepStrictEqual(S.midMarks(plan).map(m => m.key), ["m1@120", "m2@180", "m1@240"]));
t("slotsAt filters", () => assert.deepStrictEqual(S.slotsAt(plan, "post").map(s => s.id), ["e"]));
t("dueMark fires once per mark", () => {
  const marks = S.midMarks(plan), shown = {};
  assert.strictEqual(S.dueMark(marks, shown, 100), null);
  assert.strictEqual(S.dueMark(marks, shown, 121).key, "m1@120");
  assert.strictEqual(S.dueMark(marks, shown, 125), null);
});
t("dueMark seek over several marks shows ONE ad and consumes all", () => {
  const marks = S.midMarks(plan), shown = {};
  assert.strictEqual(S.dueMark(marks, shown, 500).key, "m1@120");
  assert.strictEqual(S.dueMark(marks, shown, 500), null);
});
t("dueMark with empty/undefined plan", () => { assert.deepStrictEqual(S.midMarks(null), []); assert.strictEqual(S.dueMark([], {}, 10), null); });
t("canSkip", () => { assert.ok(!S.canSkip(4, 5)); assert.ok(S.canSkip(5, 5)); assert.ok(!S.canSkip(999, 0)); });
t("retryDelay grows and caps", () => assert.deepStrictEqual([0, 1, 2, 3, 9].map(S.retryDelay), [1500, 3000, 6000, 12000, 15000]));
t("episodeFromName", () => {
  const cases = { "2.mp4": 2, "3.mp4": 3, "Ep_05 final.mp4": 5, "S01E07.mkv": 7, "Show 1080p 12.mp4": 12, "film 2024 x264 09.mp4": 9,
    "Qism 10 (720p).mp4": 10, "serial.mp4": 0, "I_Rule_the_Wasteland_Harem.mp4": 0, "100.mp4": 100, "ep 1080p.mp4": 0 };
  for (const [k, v] of Object.entries(cases)) assert.strictEqual(S.episodeFromName(k), v, k);
});
t("guessEpisodes uses names when unique", () => {
  const r = S.guessEpisodes(["10.mp4", "2.mp4", "1.mp4"], 1);
  assert.deepStrictEqual(r.map(x => [x.name, x.ep, x.source]), [["1.mp4", 1, "name"], ["2.mp4", 2, "name"], ["10.mp4", 10, "name"]]);
});
t("guessEpisodes falls back to sequence from start (no numbers / duplicates)", () => {
  assert.deepStrictEqual(S.guessEpisodes(["b.mp4", "a.mp4"], 7).map(x => [x.name, x.ep, x.source]), [["a.mp4", 7, "seq"], ["b.mp4", 8, "seq"]]);
  assert.deepStrictEqual(S.guessEpisodes(["ep1 a.mp4", "ep1 b.mp4"], 3).map(x => x.ep), [3, 4]);
  assert.deepStrictEqual(S.guessEpisodes(["x.mp4"], "abc").map(x => x.ep), [1]);
});
t("slug matches server id rule", () => {
  const re = /^[A-Za-z0-9_-]{1,32}$/;
  for (const nm of ["Sponsor Video #1.mp4", "реклама.mp4", "a".repeat(80) + ".mp4", "...", ""]) assert.ok(re.test(S.slug(nm)), nm);
  assert.strictEqual(S.slug("My Ad 01.mp4"), "my_ad_01");
});

(async () => {
  await tp("runPool respects limit and keeps order", async () => {
    let active = 0, peak = 0;
    const res = await S.runPool([1, 2, 3, 4, 5, 6], 2, async (x) => { active++; peak = Math.max(peak, active); await new Promise(r => setTimeout(r, 10)); active--; return x * 2; });
    assert.strictEqual(peak, 2);
    assert.deepStrictEqual(res.map(r => r.value), [2, 4, 6, 8, 10, 12]);
  });
  await tp("runPool isolates failures", async () => {
    const res = await S.runPool([1, 2, 3], 3, async (x) => { if (x === 2) throw new Error("boom"); return x; });
    assert.deepStrictEqual(res.map(r => r.ok), [true, false, true]);
    assert.strictEqual(res[1].error.message, "boom");
  });
  await tp("runPool empty", async () => assert.deepStrictEqual(await S.runPool([], 3, async () => 1), []));
  console.log(`sched.js: ${n} test OK` + (process.exitCode ? " (XATOLAR BOR)" : ""));
})();
