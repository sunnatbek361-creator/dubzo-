/* Pleyer va yuklash yordamchilari (sof mantiq: DOM yo'q, Node'da testlanadi).
   Neytral nom ("sched"): reklama bloklovchi ro'yxatlari 'ad'/'ads' so'zlariga qarab to'sadi. */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.Sched = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  /** 0:00 / 1:02:03 — NaN, Infinity, manfiy qiymatlarda ham xato bermaydi (video davomiyligi hali noma'lum bo'lganda). */
  function fmtDur(s) {
    s = Number(s);
    if (!isFinite(s) || s < 0) s = 0;
    s = Math.floor(s);
    var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sc = s % 60;
    var p = function (n) { return String(n).padStart(2, "0"); };
    return h ? h + ":" + p(m) + ":" + p(sc) : m + ":" + p(sc);
  }

  /** Brauzer davomiyligi noma'lum (NaN/Infinity/0) bo'lsa — serverdan kelgani. Shu "0:00 / 0:00" xatosini yo'qotadi. */
  function bestDuration(videoDur, serverDur) {
    if (isFinite(videoDur) && videoDur > 0) return videoDur;
    return isFinite(serverDur) && serverDur > 0 ? serverDur : 0;
  }

  function slotsAt(plan, position) {
    return ((plan && plan.slots) || []).filter(function (s) { return s.position === position; });
  }

  /** Barcha o'rta (mid) reklama nuqtalari, vaqt bo'yicha tartiblangan. */
  function midMarks(plan) {
    var out = [];
    slotsAt(plan, "mid").forEach(function (s) {
      (s.marks || []).forEach(function (t) { out.push({ t: t, slot: s, key: s.id + "@" + t }); });
    });
    return out.sort(function (a, b) { return a.t - b.t; });
  }

  /** Joriy vaqtgacha o'tilgan, hali ko'rsatilmagan nuqtalar. Bir sakrashda bir nechta bo'lsa — bitta reklama (hammasi "ko'rsatilgan" deb belgilanadi). */
  function dueMark(marks, shown, cur) {
    var due = marks.filter(function (m) { return m.t <= cur && !shown[m.key]; });
    due.forEach(function (m) { shown[m.key] = true; });
    return due.length ? due[0] : null;
  }

  /** Sponsor videoni o'tkazib yuborish tugmasi qachon chiqadi. skipAfter=0: hech qachon. */
  function canSkip(elapsed, skipAfter) {
    return skipAfter > 0 && elapsed >= skipAfter;
  }

  /** Qayta urinish kechikishi (ms): 1.5s, 3s, 6s ... 15s dan oshmaydi. */
  function retryDelay(attempt) {
    return Math.min(15000, 1500 * Math.pow(2, Math.max(0, attempt)));
  }

  function naturalCompare(a, b) {
    return String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: "base" });
  }

  /** Fayl nomidan qism raqami: oxirgi "oddiy" raqam (1080p, 4-xonali yil, 720, x264 kabilar hisobga olinmaydi). */
  function episodeFromName(name) {
    var base = String(name).replace(/\.[A-Za-z0-9]{2,4}$/, "");
    var cleaned = base.replace(/\b\d{3,4}\s*[pPiI]\b/g, " ").replace(/\b[xXhH]\.?26[45]\b/g, " ")
      .replace(/\b(19|20)\d{2}\b/g, " ");
    var m = cleaned.match(/\d{1,3}(?!\d)/g);
    if (!m) return 0;
    var n = parseInt(m[m.length - 1], 10);
    return n > 0 ? n : 0;
  }

  /** Ommaviy yuklash: fayllar tabiiy tartibda; raqam nomdan olinadi, bo'lmasa/takrorlansa start dan ketma-ket. */
  function guessEpisodes(names, start) {
    start = Math.max(1, parseInt(start, 10) || 1);
    var sorted = names.slice().sort(naturalCompare);
    var fromName = sorted.map(episodeFromName);
    var seen = {}, valid = fromName.every(function (n) {
      if (!n || seen[n]) return false;
      seen[n] = true;
      return true;
    });
    return sorted.map(function (name, i) {
      return valid ? { name: name, ep: fromName[i], source: "name" } : { name: name, ep: start + i, source: "seq" };
    });
  }

  /** Reklama videosi fayl id si: lotin harf/raqam/_- , 1-32 belgi (server qoidasi bilan bir xil). */
  function slug(name) {
    var s = String(name).replace(/\.[A-Za-z0-9]{2,4}$/, "").toLowerCase().replace(/[^a-z0-9_-]+/g, "_").replace(/^_+|_+$/g, "");
    return (s || "sp" + Date.now().toString(36)).slice(0, 32);
  }

  /** Bir vaqtda N ta vazifa (yuklash) — navbatdan oladi. fn(item, index) -> Promise. */
  function runPool(items, limit, fn) {
    var i = 0, results = new Array(items.length);
    function next() {
      if (i >= items.length) return Promise.resolve();
      var k = i++;
      return Promise.resolve().then(function () { return fn(items[k], k); })
        .then(function (r) { results[k] = { ok: true, value: r }; }, function (e) { results[k] = { ok: false, error: e }; })
        .then(next);
    }
    var workers = [];
    for (var w = 0; w < Math.min(limit, items.length); w++) workers.push(next());
    return Promise.all(workers).then(function () { return results; });
  }

  return { fmtDur: fmtDur, bestDuration: bestDuration, slotsAt: slotsAt, midMarks: midMarks, dueMark: dueMark,
           canSkip: canSkip, retryDelay: retryDelay, episodeFromName: episodeFromName, guessEpisodes: guessEpisodes,
           slug: slug, runPool: runPool, naturalCompare: naturalCompare };
});
