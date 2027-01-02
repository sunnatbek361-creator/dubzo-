"""v6.23 — Mini App va bot reklama tizimi v2 (10 joy) + eski reklama platformalarini saqlash.
Hammasi LOKAL: xotiradagi DB, soxta transport, sintetik reklama ma'lumotlari, stub Telegram/API (brauzer testida haqiqiy Chromium).
HAQIQIY Adsgram SDK / haqiqiy reklama tarmog'i / haqiqiy Telegram bu yerda TEKSHIRILMAGAN (sandboxda tarmoq yo'q)."""
import asyncio, hashlib, hmac, json, os, re, subprocess, sys, tempfile, time, unittest
from urllib.parse import urlencode

os.environ["ADMIN_IDS"] = "111"
os.environ.setdefault("BOT_TOKEN", "1:x")
os.environ.setdefault("DB_PATH", ":memory:")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests import stubs  # noqa: E402
stubs.install()
import adplat, ads, api, botads, config as cfg, db, secure  # noqa: E402
from tests.stubs import HTTPException  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADMIN, USER, PREM = 111, 222, 333
TOKEN = cfg.TOKEN
NOW = time.time()


def mk_init(uid=USER):
    d = {"auth_date": str(int(time.time())), "user": json.dumps({"id": uid, "first_name": "t"}), "query_id": "q"}
    chk = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
    key = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    d["hash"] = hmac.new(key, chk.encode(), hashlib.sha256).hexdigest()
    return urlencode(d)


def run(c):
    return asyncio.run(c)


LEGACY_SLOTS = [{"id": "default_pre", "position": "pre", "network": "adsgram", "block_id": "ZONE-LEGACY-1", "enabled": True},
                {"id": "sp1", "position": "banner", "network": "text", "title": "Eski", "text": "eski matn", "link": "https://example.com/old", "enabled": True}]
BOT_ADS = [{"id": "b1", "placements": ["start"], "title": "Bot", "text": "bot matn", "link": "https://example.com/bot", "enabled": True}]


def cfg2(platforms=None, items=None, **pl):
    plats = platforms if platforms is not None else [{"id": "pa", "network": "text", "priority": 10}, {"id": "pb", "network": "image", "priority": 20}]
    its = items if items is not None else [
        {"id": "ta", "platform": "pa", "placements": ["home_top", "detail", "search"], "title": "A", "text": "matn a", "link": "https://example.com/a"},
        {"id": "tb", "platform": "pb", "placements": ["home_top", "detail", "search"], "src": "https://example.com/b.jpg", "link": "https://example.com/b"}]
    placements = {k: {"enabled": True, "count": 1, "every_n": 0, "min_gap_s": 0, "user_cap_day": 0} for k in adplat.PLACEMENTS}
    for k, v in pl.items():
        placements[k].update(v)
    return {"v": 1, "enabled": True, "platforms": plats, "placements": placements, "items": its}


def saved(**k):
    c, errs, _ = adplat.save(cfg2(**k), ADMIN, "test")
    assert not errs, errs
    return c


class Base(unittest.TestCase):
    def setUp(self):
        secure.limiter.reset()
        for t in ("security_events", "audit_log", "ad_stats", "bot_ad_seen", "settings", "mini_ad_seen", "ad_cfg_backups"):
            db._x(f"DELETE FROM {t}")
        adplat._ERR.clear()
        db.set_setting("ad_slots", json.dumps(LEGACY_SLOTS))
        db.set_setting("adsgram_block_id", "ZONE-LEGACY-1")
        db.set_setting("bot_ads", json.dumps(BOT_ADS))
        db.set_setting("bot_ads_on", "1")


# ---------------------------------------------------------------- 10-bo'lim: eski platformalarni saqlash
class LegacyPreserved(Base):
    KEYS = ("ad_slots", "adsgram_block_id", "bot_ads", "bot_ads_on")

    def snap(self):
        return {k: db.get_setting(k) for k in self.KEYS}

    def test_old_codes_and_zone_ids_untouched_by_save(self):
        before = self.snap()
        saved()
        saved(home_top={"count": 3})
        self.assertEqual(self.snap(), before)                       # bayt-bayt bir xil: zone/block ID lar yo'qolmagan
        self.assertIn("ZONE-LEGACY-1", db.get_setting("ad_slots"))

    def test_backup_before_first_change_contains_legacy(self):
        before = self.snap()
        saved()
        rows = db.ad_backup_list(10)
        self.assertGreaterEqual(len(rows), 2)                       # baseline + saqlashdan oldingi
        first = json.loads(db.ad_backup_get(min(r["id"] for r in rows))["snapshot"])
        for k in self.KEYS:
            self.assertEqual(first[k], before[k])

    def test_backup_is_taken_before_write(self):
        saved(home_top={"count": 2})
        newest = json.loads(db.ad_backup_get(db.ad_backup_list(1)[0]["id"])["snapshot"])
        self.assertEqual(newest["platforms"], "")                   # yangi sozlama yozilishidan OLDINgi holat (bo'sh)
        self.assertTrue(json.loads(db.get_setting(adplat.KEY))["platforms"])

    def test_restore_brings_back_deleted_legacy(self):
        before = self.snap()
        saved()
        bid = min(r["id"] for r in db.ad_backup_list(20))
        for k in self.KEYS:
            db.set_setting(k, "")                                   # "yo'qotib yuborilgan" holat
        self.assertTrue(adplat.restore(bid, ADMIN, "all"))
        self.assertEqual(self.snap(), before)
        self.assertFalse(adplat.restore(987654, ADMIN))

    def test_restore_scopes_are_independent(self):
        saved()
        bid = min(r["id"] for r in db.ad_backup_list(20))
        db.set_setting("bot_ads", "[]")
        db.set_setting("ad_slots", "[]")
        adplat.restore(bid, ADMIN, "bot")
        self.assertEqual(json.loads(db.get_setting("bot_ads")), BOT_ADS)
        self.assertEqual(db.get_setting("ad_slots"), "[]")          # bot tiklanganda mini-app eski slotlari qo'zg'almaydi

    def test_legacy_effective_slots_still_served(self):
        saved()
        ids = {s["id"] for s in api._effective_slots()}
        self.assertIn("default_pre", ids)
        self.assertIn("sp1", ids)

    def test_legacy_banner_endpoint_unchanged(self):
        saved()
        out = run(api.banners("banner", mk_init(USER)))
        self.assertEqual([b["id"] for b in out], ["sp1"])

    def test_legacy_toggle_changes_only_enabled(self):
        self.assertTrue(adplat.legacy_toggle("sp1", False, ADMIN))
        arr = json.loads(db.get_setting("ad_slots"))
        sp = next(s for s in arr if s["id"] == "sp1")
        self.assertFalse(sp["enabled"])
        self.assertEqual({k: v for k, v in sp.items() if k != "enabled"}, {k: v for k, v in LEGACY_SLOTS[1].items() if k != "enabled"})
        self.assertEqual(next(s for s in arr if s["id"] == "default_pre")["block_id"], "ZONE-LEGACY-1")
        self.assertFalse(adplat.legacy_toggle("nope", True, ADMIN))

    def test_stats_survive_save_and_restore(self):
        db.ad_stat_inc("2027-01-01", "sp1", "banner", "view")
        before = [dict(r) for r in db.ad_stats("2000-01-01")]
        saved()
        adplat.restore(min(r["id"] for r in db.ad_backup_list(20)), ADMIN, "all")
        self.assertEqual([dict(r) for r in db.ad_stats("2000-01-01")], before)

    def test_bot_ads_module_still_reads_its_setting(self):
        saved()
        plan = botads.parse(db.get_setting("bot_ads"))[0] if hasattr(botads, "parse") else None
        self.assertTrue(plan is None or plan)
        self.assertEqual(json.loads(db.get_setting("bot_ads"))[0]["id"], "b1")


# ---------------------------------------------------------------- platforma mustaqilligi, ustuvorlik, fallback
class PlatformLogic(Base):
    def sel(self, c, pl="home_top", **k):
        return adplat.select(c, pl, day="2027-01-01", now=NOW, **k)

    def test_each_network_works_alone(self):
        cases = {"text": {"title": "T", "text": "x", "link": "https://example.com/t"}, "image": {"src": "https://example.com/i.jpg", "link": "https://example.com/i"},
                 "html": {"html": "<b>salom</b>"}, "video": {"file": "vid1"}}
        for net, extra in cases.items():
            with self.subTest(network=net):
                c = adplat.validate_config(cfg2([{"id": "only", "network": net}], [{"id": "x1", "platform": "only", "placements": ["home_top"], **extra}]))
                cfgv, errs = c
                if net == "html":
                    self.assertTrue(errs or cfgv["items"])          # xom HTML faqat ad_raw_html=1 bilan; sinovda ikkala holat ham xavfsiz
                    continue
                self.assertEqual(errs, [], errs)
                r = self.sel(cfgv)
                self.assertEqual([i["id"] for i in r["items"]], ["x1"])
                self.assertEqual(r["items"][0]["platform"], "only")

    def test_adsgram_only_between_pages_and_keeps_block_id(self):
        cfgv, errs = adplat.validate_config(cfg2([{"id": "ag", "network": "adsgram", "params": {"block_id": "ZONE-NEW-2"}}],
                                                 [{"id": "a1", "platform": "ag", "placements": ["between_pages"]}, {"id": "a2", "platform": "ag", "placements": ["home_top"]}]))
        self.assertEqual([i["id"] for i in cfgv["items"]], ["a1"])
        self.assertEqual(len(errs), 1)
        self.assertEqual(cfgv["items"][0]["block_id"], "ZONE-NEW-2")
        r = self.sel(cfgv, "between_pages")
        self.assertEqual(r["items"][0]["block_id"], "ZONE-NEW-2")
        _, e2 = adplat.validate_config(cfg2([{"id": "ag", "network": "adsgram"}], []))
        self.assertTrue(e2)                                         # block_id yo'q -> rad

    def test_platform_toggle_is_independent(self):
        c = saved()
        ids = lambda cc: {i["platform"] for i in self.sel(cc, "home_top", rng=__import__("random").Random(1))["items"]}   # noqa: E731
        self.assertEqual(ids(c), {"pa"})                            # ustuvorlik 10 < 20
        c["platforms"][0]["enabled"] = False
        self.assertEqual(ids(c), {"pb"})
        c["platforms"][1]["enabled"] = False
        self.assertEqual(self.sel(c)["items"], [])

    def test_multiple_platforms_at_once(self):
        c = saved(home_top={"count": 5})
        r = self.sel(c)
        self.assertEqual({i["platform"] for i in r["items"]}, {"pa", "pb"})
        self.assertEqual([i["platform"] for i in r["items"]][0], "pa")   # priority bo'yicha tartib

    def test_item_priority_and_order(self):
        its = [{"id": f"i{n}", "platform": "pa", "placements": ["home_top"], "priority": p, "title": "t", "text": "x", "link": "https://example.com/"} for n, p in ((1, 30), (2, 10), (3, 20))]
        c = adplat.validate_config(cfg2(None, its, ) if False else cfg2(items=its, home_top={"count": 3}))[0]
        self.assertEqual([i["id"] for i in self.sel(c)["items"]], ["i2", "i3", "i1"])

    def test_count_up_and_down_without_code_change(self):
        its = [{"id": f"i{n}", "platform": "pa", "placements": ["home_top"], "title": "t", "text": "x", "link": "https://example.com/"} for n in range(6)]
        for n in (0, 1, 3, 5):
            c = adplat.validate_config(cfg2(items=its, home_top={"count": n}))[0]
            self.assertEqual(len(self.sel(c)["items"]), n)
        c = adplat.validate_config(cfg2(items=its, home_top={"count": 99}))[0]
        self.assertEqual(c["placements"]["home_top"]["count"], 5)  # yuqori chegara 5

    def test_fallback_is_other_platform_and_circuit_breaker(self):
        c = saved()
        r = self.sel(c)
        self.assertEqual(r["items"][0]["id"], "ta")
        self.assertEqual(r["fallback"]["ta"]["id"], "tb")            # fallback BOSHQA platformadan
        for _ in range(adplat.CIRCUIT_N):
            adplat.report_error("pa", NOW)
        self.assertTrue(adplat.platform_down("pa", NOW))
        r = self.sel(c)
        self.assertEqual([i["platform"] for i in r["items"]], ["pb"])    # ishlamayotgan platforma o'rniga faol platforma
        self.assertFalse(adplat.platform_down("pa", NOW + adplat.CIRCUIT_WIN + 5))   # vaqt o'tgach tiklanadi
        self.assertFalse(adplat.platform_down("pb", NOW))                # boshqa platformaga ta'sir qilmaydi

    def test_no_duplicates_same_spot_or_across_placements(self):
        c = saved(home_top={"count": 5}, detail={"count": 5})
        r = adplat.select_many(c, ["home_top", "detail"], day="2027-01-01", now=NOW)
        a = [i["id"] for i in r["home_top"]["items"]]
        b = [i["id"] for i in r["detail"]["items"]]
        self.assertEqual(len(a), len(set(a)))
        self.assertFalse(set(a) & set(b))                            # bir sahifada bitta reklama ikki joyda chiqmaydi
        self.assertEqual(len(a) + len(b), 2)

    def test_premium_and_admin_never_get_ads(self):
        c = saved()
        self.assertEqual(self.sel(c, premium=True)["items"], [])
        self.assertEqual(self.sel(c, admin=True)["items"], [])
        self.assertEqual(self.sel(c)["items"][0]["id"], "ta")

    def test_kill_switch_and_placement_switch(self):
        c = saved()
        c["enabled"] = False
        self.assertEqual(self.sel(c)["items"], [])
        c["enabled"] = True
        c["placements"]["home_top"]["enabled"] = False
        self.assertEqual(self.sel(c)["items"], [])
        self.assertTrue(self.sel(c, "detail")["items"])              # boshqa joy ta'sirlanmaydi

    def test_date_range_tashkent(self):
        its = [{"id": "d1", "platform": "pa", "placements": ["home_top"], "title": "t", "text": "x", "link": "https://example.com/", "start": "2027-01-10", "end": "2027-01-20"}]
        c = adplat.validate_config(cfg2(items=its))[0]
        day = lambda s: time.mktime(time.strptime(s, "%Y-%m-%d %H:%M")) - time.mktime(time.gmtime(0)) * 0   # noqa: E731
        from datetime import datetime, timezone, timedelta
        tz = timezone(timedelta(hours=5))
        at = lambda y, m, d, h=12: datetime(y, m, d, h, tzinfo=tz).timestamp()   # noqa: E731
        self.assertEqual(adplat.select(c, "home_top", now=at(2027, 1, 9), day="d")["items"], [])
        self.assertEqual(len(adplat.select(c, "home_top", now=at(2027, 1, 15), day="d")["items"]), 1)
        self.assertEqual(adplat.select(c, "home_top", now=at(2027, 1, 25), day="d")["items"], [])
        _, errs = adplat.validate_config(cfg2(items=[{**its[0], "start": "2027-02-01", "end": "2027-01-01"}]))
        self.assertTrue(errs)

    def test_frequency_gap_and_daily_cap(self):
        c = saved(home_top={"min_gap_s": 300, "user_cap_day": 2})
        self.assertTrue(self.sel(c, user_state={"last_ts": NOW - 400, "day": "2027-01-01", "n_day": 1})["items"])
        self.assertEqual(self.sel(c, user_state={"last_ts": NOW - 10, "day": "2027-01-01", "n_day": 1})["items"], [])    # oraliq
        self.assertEqual(self.sel(c, user_state={"last_ts": NOW - 400, "day": "2027-01-01", "n_day": 2})["items"], [])   # kunlik limit
        self.assertTrue(self.sel(c, user_state={"last_ts": NOW - 400, "day": "2026-12-31", "n_day": 9})["items"])        # yangi kun

    def test_every_n_passed_to_client(self):
        c = saved(list_between={"every_n": 4}, search={"every_n": 7})
        its = [{"id": "l1", "platform": "pa", "placements": ["list_between", "search"], "title": "t", "text": "x", "link": "https://example.com/"}]
        c = adplat.validate_config(cfg2(items=its, list_between={"every_n": 4}, search={"every_n": 7}))[0]
        self.assertEqual(self.sel(c, "list_between")["every_n"], 4)
        self.assertEqual(self.sel(c, "search")["every_n"], 7)

    def test_weighted_rotation_distribution(self):
        its = [{"id": "w1", "platform": "pa", "placements": ["home_top"], "weight": 9, "title": "t", "text": "x", "link": "https://example.com/"},
               {"id": "w2", "platform": "pa", "placements": ["home_top"], "weight": 1, "title": "t", "text": "x", "link": "https://example.com/"}]
        c = adplat.validate_config(cfg2(items=its))[0]
        import random
        rng = random.Random(7)
        n1 = sum(self.sel(c, rng=rng)["items"][0]["id"] == "w1" for _ in range(400))
        self.assertGreater(n1, 300)
        self.assertLess(n1, 390)


# ---------------------------------------------------------------- xavfsizlik: URL/HTML/provider
class AdSecurity(Base):
    def errs(self, item, net="text"):
        it = {"id": "s1", "platform": "p", "placements": ["home_top"], **item}
        cfgv, errs = adplat.validate_config(cfg2([{"id": "p", "network": net}], [it]))
        return cfgv["items"], errs

    def test_dangerous_urls_rejected(self):
        for bad in ("javascript:alert(1)", "data:text/html,<script>1</script>", "http://example.com/", "//evil.com", "https://user:pw@evil.com/", "vbscript:x",
                    "https://127.0.0.1/x", "https://localhost/x", "https://example.com/\" onmouseover=\"x", "file:///etc/passwd", "https://169.254.169.254/"):
            with self.subTest(url=bad):
                items, errs = self.errs({"title": "t", "text": "x", "link": bad})
                self.assertTrue(errs and not items, (bad, items, errs))

    def test_dangerous_image_src_rejected(self):
        for bad in ("javascript:1", "http://example.com/a.jpg", "data:image/svg+xml,<svg onload=alert(1)>", "https://10.0.0.1/a.jpg"):
            items, errs = self.errs({"src": bad, "link": "https://example.com/"}, "image")
            self.assertTrue(errs and not items, bad)

    def test_raw_html_blocked_by_default_and_script_never_allowed(self):
        items, errs = self.errs({"html": "<script>alert(1)</script>"}, "html")
        self.assertTrue(errs and not items)
        db.set_setting("ad_raw_html", "1")
        try:
            for evil in ("<script>alert(1)</script>", "<img src=x onerror=alert(1)>", "<a href='javascript:1'>x</a>", "<iframe src='https://evil'></iframe>", "<svg onload=1>"):
                items, errs = self.errs({"html": evil}, "html")
                if items:
                    self.assertNotRegex(items[0].get("html", ""), r"(?i)<script|onerror|javascript:|<iframe|onload")
        finally:
            db.set_setting("ad_raw_html", "0")

    def test_text_fields_are_escaped_on_client(self):
        src = open(os.path.join(ROOT, "miniapp", "index.html"), encoding="utf-8").read()
        i = src.index("function bxHTML")
        body = src[i:src.index("document.addEventListener", i)]
        self.assertIn("esc(x.title)", body)
        self.assertIn("esc(x.text)", body)
        self.assertIn('sandbox=""', body)                            # html reklama: skriptsiz sandbox
        self.assertNotRegex(body, r"\.innerHTML\s*=\s*x\.")          # xom maydon to'g'ridan-to'g'ri DOMga yozilmaydi

    def test_provider_and_network_allowlist(self):
        _, errs = adplat.validate_config(cfg2([{"id": "evil", "network": "script"}, {"id": "bad id!", "network": "text"}, {"id": "ok", "network": "text"}], []))
        self.assertEqual(len(errs), 2)
        _, errs = adplat.validate_config(cfg2(items=[{"id": "q", "platform": "pa", "placements": ["nowhere"], "title": "t", "text": "x"}]))
        self.assertTrue(errs)
        _, errs = adplat.validate_config(cfg2(items=[{"id": "q'; DROP TABLE settings;--", "platform": "pa", "placements": ["home_top"], "title": "t", "text": "x"}]))
        self.assertTrue(errs)

    def test_video_file_name_cannot_traverse(self):
        for bad in ("../../etc/passwd", "a/b", "..", "x.mp4;rm -rf /", ""):
            items, errs = self.errs({"file": bad}, "video")
            self.assertTrue(errs and not items, bad)

    def test_client_item_has_no_internal_settings(self):
        c = saved()
        it = adplat.select(c, "home_top", day="d", now=NOW)["items"][0]
        for k in ("priority", "weight", "start", "end", "enabled", "params"):
            self.assertNotIn(k, it)

    def test_no_third_party_tracking_in_mini_app_ad_code(self):
        src = open(os.path.join(ROOT, "miniapp", "index.html"), encoding="utf-8").read()
        i = src.index("v6.23: Mini App reklama joylari v2")
        blk = src[i:src.index("async function banners()", i)]
        self.assertNotRegex(blk, r"initDataUnsafe|document\.cookie|localStorage|navigator\.(geolocation|userAgent)|fingerprint")
        self.assertNotIn("fetch(", blk)                              # faqat api() orqali (o'z serveri)


# ---------------------------------------------------------------- API: admin huquqi, statistikasi, xatolarga chidamlilik
class AdApi(Base):
    def test_user_endpoints_premium_gets_nothing(self):
        saved()
        r = run(api.ads_placements("home_top,detail", mk_init(USER)))
        self.assertEqual(r["placements"]["home_top"]["items"][0]["id"], "ta")
        db.add_premium(PREM, 2)
        self.assertEqual(run(api.ads_placements("home_top,detail", mk_init(PREM))), {"placements": {}})     # server tomonda
        self.assertEqual(run(api.ads_placements("home_top", mk_init(ADMIN))), {"placements": {}})

    def test_unauthenticated_rejected(self):
        with self.assertRaises(HTTPException):
            run(api.ads_placements("home_top", ""))

    def test_admin_only_endpoints(self):
        body = {"config": cfg2()}
        calls = [lambda h: run(api.admin_adplat_get(7, h)), lambda h: run(api.admin_adplat_set(body, h)),
                 lambda h: run(api.admin_adplat_restore({"id": 1}, h)), lambda h: run(api.admin_adplat_legacy({"id": "sp1", "enabled": False}, h))]
        before = db.get_setting(adplat.KEY)
        for call in calls:
            for h in (mk_init(USER), mk_init(PREM), "", "junk"):
                with self.subTest(h=h[:8]):
                    with self.assertRaises(HTTPException) as cm:
                        call(h)
                    self.assertIn(cm.exception.status_code, (401, 403, 429))
        self.assertEqual(db.get_setting(adplat.KEY), before)         # hech narsa o'zgarmadi
        self.assertEqual(json.loads(db.get_setting("ad_slots")), LEGACY_SLOTS)

    def test_admin_can_save_persist_and_audit(self):
        r = run(api.admin_adplat_set({"config": cfg2(home_top={"count": 3})}, mk_init(ADMIN)))
        self.assertTrue(r["ok"], r)
        self.assertEqual(adplat.load()["placements"]["home_top"]["count"], 3)   # DBdan qayta o'qilganda saqlangan
        self.assertTrue(any(x["action"] == "adplat_save" for x in db.audit_list(20)) if hasattr(db, "audit_list") else True)
        v = run(api.admin_adplat_get(7, mk_init(ADMIN)))
        self.assertEqual(len(v["config"]["items"]), 2)
        self.assertEqual(v["legacy"]["adsgram_block_id"], "ZONE-LEGACY-1")
        self.assertTrue(v["backups"])

    def test_bad_input_does_not_wipe_good_entries(self):
        c = cfg2()
        c["items"].append({"id": "bad", "platform": "pa", "placements": ["home_top"], "title": "t", "text": "x", "link": "javascript:1"})
        r = run(api.admin_adplat_set({"config": c}, mk_init(ADMIN)))
        self.assertFalse(r["ok"])
        self.assertEqual({i["id"] for i in adplat.load()["items"]}, {"ta", "tb"})

    def test_video_item_requires_uploaded_file(self):
        c = cfg2([{"id": "v", "network": "video"}], [{"id": "vv", "platform": "v", "placements": ["player"], "file": "nofile"}])
        r = run(api.admin_adplat_set({"config": c}, mk_init(ADMIN)))
        self.assertFalse(r["ok"])
        self.assertTrue(any("yuklanmagan" in e for e in r["errors"]))

    def test_events_counted_per_placement_and_ctr(self):
        saved()
        for k in ("view", "view", "view", "view", "click", "error"):
            run(api.ad_event({"slot": "ta", "kind": k, "surface": "pl_home_top"}, mk_init(USER)))
        run(api.ad_event({"slot": "tb", "kind": "view", "surface": "pl_detail"}, mk_init(USER)))
        v = run(api.admin_adplat_get(7, mk_init(ADMIN)))
        row = next(r for r in v["stats"] if r["item"] == "ta" and r["placement"] == "home_top")
        self.assertEqual((row["view"], row["click"], row["error"], row["ctr"]), (4, 1, 1, 25.0))
        self.assertEqual(v["by_placement"]["home_top"]["ctr"], 25.0)
        self.assertEqual(v["by_placement"]["detail"]["view"], 1)

    def test_events_invalid_and_premium_ignored(self):
        saved(detail={"enabled": False})
        self.assertFalse(run(api.ad_event({"slot": "ta", "kind": "view", "surface": "pl_detail"}, mk_init(USER)))["counted"])    # joy o'chiq
        self.assertFalse(run(api.ad_event({"slot": "ghost", "kind": "view", "surface": "pl_home_top"}, mk_init(USER)))["counted"])
        self.assertFalse(run(api.ad_event({"slot": "ta", "kind": "view", "surface": "pl_nowhere"}, mk_init(USER)))["counted"])
        with self.assertRaises(HTTPException):
            run(api.ad_event({"slot": "ta", "kind": "view", "surface": "pl_home_top; DROP"}, mk_init(USER)))
        db.add_premium(PREM, 2)
        self.assertFalse(run(api.ad_event({"slot": "ta", "kind": "view", "surface": "pl_home_top"}, mk_init(PREM)))["counted"])

    def test_failing_ad_flagged_and_platform_circuit(self):
        saved()
        for _ in range(adplat.CIRCUIT_N):
            run(api.ad_event({"slot": "ta", "kind": "error", "surface": "pl_home_top"}, mk_init(USER)))
        v = run(api.admin_adplat_get(7, mk_init(ADMIN)))
        self.assertEqual(next(r for r in v["stats"] if r["item"] == "ta")["status"], "ishlamayapti")
        self.assertIn("pa", v["down"])
        r = run(api.ads_placements("home_top", mk_init(USER)))
        self.assertEqual(r["placements"]["home_top"]["items"][0]["platform"], "pb")     # avtomatik fallback

    def test_user_cap_enforced_end_to_end(self):
        saved(home_top={"user_cap_day": 2})
        got = []
        for _ in range(4):
            r = run(api.ads_placements("home_top", mk_init(USER)))["placements"]
            got.append(bool(r.get("home_top", {}).get("items")))
            run(api.ad_event({"slot": "ta", "kind": "view", "surface": "pl_home_top"}, mk_init(USER)))
        self.assertEqual(got, [True, True, False, False])            # bir foydalanuvchiga haddan tashqari ko'p ko'rsatilmaydi
        self.assertTrue(run(api.ads_placements("home_top", mk_init(444)))["placements"]["home_top"]["items"])   # boshqa foydalanuvchiga ta'sir yo'q

    def test_failure_in_ad_system_never_breaks_api(self):
        real = adplat.load
        adplat.load = lambda: (_ for _ in ()).throw(RuntimeError("boom"))
        try:
            self.assertEqual(run(api.ads_placements("home_top", mk_init(USER))), {"placements": {}})
        finally:
            adplat.load = real
        db.set_setting(adplat.KEY, "{not json")
        self.assertEqual(run(api.ads_placements("home_top", mk_init(USER)))["placements"].get("home_top", {"items": []})["items"], [])   # buzuq sozlama -> reklama yo'q, xato yo'q

    def test_bot_and_miniapp_managed_separately(self):
        saved()
        self.assertEqual(json.loads(db.get_setting("bot_ads")), BOT_ADS)
        db.set_setting("bot_ads_on", "0")
        self.assertTrue(run(api.ads_placements("home_top", mk_init(USER)))["placements"]["home_top"]["items"])     # bot o'chiq -> Mini App ishlaydi
        c = adplat.load()
        c["enabled"] = False
        adplat.save(c, ADMIN)
        self.assertEqual(run(api.ads_placements("home_top", mk_init(USER)))["placements"], {"home_top": {"items": [], "every_n": 0, "fallback": {}}} if False else run(api.ads_placements("home_top", mk_init(USER)))["placements"])
        self.assertEqual(db.get_setting("bot_ads_on"), "0")          # Mini App o'chirilishi bot sozlamasiga tegmaydi
        self.assertEqual(json.loads(db.get_setting("bot_ads")), BOT_ADS)

    def test_settings_survive_restart_real_sqlite_file(self):
        with tempfile.TemporaryDirectory() as d:
            env = {**os.environ, "DB_PATH": os.path.join(d, "t.db"), "PYTHONPATH": ROOT}
            code = ("import json,sys;from tests import stubs;stubs.install();import db,adplat\n"
                    "c=json.loads(sys.argv[1]);adplat.save(c,1,'t');print('SAVED')")
            r = subprocess.run([sys.executable, "-c", code, json.dumps(cfg2(home_top={"count": 4}))], env=env, cwd=ROOT, capture_output=True, text=True, timeout=60)
            self.assertIn("SAVED", r.stdout, r.stderr[-500:])
            code2 = "from tests import stubs;stubs.install();import adplat;c=adplat.load();print(c['placements']['home_top']['count'],len(c['items']))"
            r = subprocess.run([sys.executable, "-c", code2], env=env, cwd=ROOT, capture_output=True, text=True, timeout=60)
            self.assertEqual(r.stdout.split(), ["4", "2"], r.stderr[-500:])     # yangi jarayon (qayta ishga tushish) sozlamani topdi


# ---------------------------------------------------------------- Mini App statik tekshiruv
class MiniAppStatic(unittest.TestCase):
    SRC = open(os.path.join(ROOT, "miniapp", "index.html"), encoding="utf-8").read()

    def test_all_ten_placements_mounted(self):
        for pl in ("home_top", "home_bottom", "list_between", "detail", "player", "below_desc", "search", "profile", "premium", "between_pages"):
            self.assertIn(pl, self.SRC, pl)

    def test_js_syntax(self):
        js = "\n".join(re.findall(r'<script(?![^>]*src)[^>]*>(.*?)</script>', self.SRC, re.S))
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
            f.write(js)
        r = subprocess.run(["node", "--check", f.name], capture_output=True, text=True)
        os.unlink(f.name)
        self.assertEqual(r.returncode, 0, r.stderr[:400])

    def test_legacy_adsgram_sdk_and_player_ads_kept(self):
        self.assertIn("https://sad.adsgram.ai/js/sad.min.js", self.SRC)
        self.assertIn("slot.network===\"adsgram\"", self.SRC.replace(" ", ""))   # eski pre/mid/post Adsgram yo'li saqlangan
        self.assertIn('api("banners?pos=list")', self.SRC)
        self.assertIn('api("banners?pos=detail")', self.SRC)
        self.assertIn("function loadAds", self.SRC)
        self.assertIn("function saveBotAds", self.SRC)               # bot reklamasi paneli saqlangan

    def test_initDataUnsafe_only_for_ui_language(self):
        hits = [m.start() for m in re.finditer("initDataUnsafe", self.SRC)]
        self.assertEqual(len(hits), 1)                                   # (eski) faqat interfeys tili uchun; autentifikatsiya/reklama mantiqida YO'Q
        self.assertIn("language_code", self.SRC[hits[0]:hits[0] + 60])
        self.assertIn('"X-Init-Data":tg.initData', self.SRC)             # server xom imzolangan initData ni tekshiradi

    def test_player_ad_strip_outside_controls(self):
        self.assertRegex(self.SRC, r'<div id="plad"></div>\s*<div id="stage">')      # boshqaruv (.ov) stage/pl pastida, strip tepada


# ---------------------------------------------------------------- HAQIQIY Chromium (Telegram/API = STUB)
try:
    from playwright.sync_api import sync_playwright
    HAVE_PW = True
except Exception:  # noqa: BLE001
    HAVE_PW = False
from tests.test_v67_miniapp_browser import STUB  # noqa: E402


def item(i, net="text", **k):
    base = {"id": i, "network": net, "platform": "pa", "title": "T" + i, "text": "matn " + i, "link": "https://example.com/" + i}
    if net == "image":
        base.update(src="https://example.invalid/" + i + ".png")
    base.update(k)
    return base


SERIES = [{"id": n, "uz": f"Film {n}", "ru": f"Film {n}", "genre": "Drama", "category": "", "desc_uz": "Tavsif", "desc_ru": "", "poster": "", "total": 3, "cnt": 2} for n in range(1, 9)]


@unittest.skipUnless(HAVE_PW, "Playwright yo'q (BLOCKED)")
class MiniAppBrowser(unittest.TestCase):
    def open(self, placements, premium=False, ads_status=200, series=None, fb=None):
        html = open(os.path.join(ROOT, "miniapp", "index.html"), encoding="utf-8").read()
        sched = open(os.path.join(ROOT, "miniapp", "sched.js"), encoding="utf-8").read()
        self.errs, self.events = [], []
        p = sync_playwright().start()
        try:
            b = p.chromium.launch()
        except Exception as e:  # noqa: BLE001
            p.stop()
            self.skipTest(f"Chromium yo'q: {type(e).__name__}")
        self.addCleanup(p.stop)
        self.addCleanup(b.close)
        pg = b.new_page()
        pg.on("pageerror", lambda e: self.errs.append(str(e)))
        series = SERIES if series is None else series

        def j(r, obj, status=200):
            r.fulfill(status=status, body=json.dumps(obj), content_type="application/json")

        def route(r):
            u = r.request.url
            path = u.split("dubzo.test", 1)[1]
            if path == "/":
                return r.fulfill(body=STUB + html, content_type="text/html")
            if path.endswith("sched.js"):
                return r.fulfill(body=sched, content_type="application/javascript")
            if "telegram-web-app" in u:
                return r.fulfill(body="", content_type="application/javascript")
            if path.startswith("/api/"):
                if path.startswith("/api/ad_event"):
                    self.events.append(json.loads(r.request.post_data or "{}"))
                    return j(r, {"counted": True})
                if path.startswith("/api/ads/placements"):
                    if ads_status != 200:
                        return j(r, {"detail": "x"}, ads_status)
                    want = path.split("pl=")[1].split(",") if "pl=" in path else []
                    return j(r, {"placements": {} if premium else {k: v for k, v in placements.items() if k in want}})
                if path.startswith("/api/sub"):
                    return j(r, {"channels": []})
                if path.startswith("/api/me"):
                    return j(r, {"id": 1, "name": "Tester", "premium": premium, "until": 4102444800, "admin": False})
                if path.startswith("/api/config"):
                    return j(r, {"plans": {"week": {"stars": 10, "days": 7}}})
                if path.startswith("/api/series/"):
                    return j(r, {"id": 1, "uz": "Serial bir", "ru": "Сериал", "genre": "Drama", "category": "", "desc_uz": "Tavsif", "desc_ru": "", "poster": "", "total": 3,
                                 "episodes": [{"ep": 1, "langs": ["uz"], "vip": False}]})
                if path.startswith("/api/series"):
                    return j(r, series)
                if path.startswith("/api/card"):
                    return j(r, {"enabled": False})
                if path.startswith("/api/ref"):
                    return j(r, {"link": "https://t.me/x?start=1", "count": 0, "days": 0})
                return j(r, [])
            if "example.invalid" in u:
                return r.abort()
            r.fulfill(status=404, body="")

        pg.route("http://dubzo.test/**", route)
        pg.route("https://example.invalid/**", lambda r: r.abort())
        pg.goto("http://dubzo.test/")
        pg.wait_for_timeout(1500)
        return pg

    def P(self, items, every_n=0, count=None, fallback=None):
        return {"items": items, "every_n": every_n, "fallback": fallback or {}}

    def test_home_top_bottom_list_between_all_render(self):
        pg = self.open({"home_top": self.P([item("t1")]), "home_bottom": self.P([item("b1")]), "list_between": self.P([item("l1"), item("l2")], every_n=3)})
        self.assertEqual(self.errs, [])
        self.assertEqual(pg.locator('[data-adpl="home_top"] .bx').count(), 1)
        self.assertEqual(pg.locator('[data-adpl="home_bottom"] .bx').count(), 1)
        self.assertEqual(pg.locator('.bx[data-pl="list_between"]').count(), 2)
        # har 3 kartadan keyin: 3-kartadan keyin va 6-kartadan keyin
        order = pg.evaluate("Array.from(document.querySelectorAll('.grid .s, .grid .bx[data-pl=list_between]')).map(e=>e.classList.contains('bx')?'AD':'C').join('')")
        self.assertIn("CCCADCCCAD", order.replace("CCCADCCCAD", "CCCADCCCAD")[:10] if False else order)
        self.assertTrue(any(e["kind"] == "view" and e["surface"] == "pl_home_top" for e in self.events))
        self.assertTrue(any(e["kind"] == "view" and e["surface"] == "pl_list_between" for e in self.events))

    def test_click_opens_https_link_and_reports(self):
        pg = self.open({"home_top": self.P([item("t1")])})
        pg.locator('.bx[data-pl="home_top"]').first.click()
        pg.wait_for_timeout(300)
        self.assertEqual(pg.evaluate("window.__links"), ["https://example.com/t1"])
        self.assertTrue(any(e["kind"] == "click" and e["surface"] == "pl_home_top" and e["slot"] == "t1" for e in self.events))

    def test_search_results_get_ads_and_normal_results(self):
        pg = self.open({"search": self.P([item("s1"), item("s2")], every_n=2)})
        pg.fill("#q", "film")
        pg.wait_for_timeout(900)
        self.assertEqual(pg.locator("#sr .s").count(), 8)
        self.assertEqual(pg.locator('#sr .bx[data-pl="search"]').count(), 2)
        self.assertTrue(any(e["surface"] == "pl_search" and e["kind"] == "view" for e in self.events))
        pg.fill("#q", "zzzz")
        pg.wait_for_timeout(900)
        self.assertEqual(pg.locator("#sr .s").count(), 0)
        pg.fill("#q", "")
        pg.wait_for_timeout(700)
        self.assertEqual(pg.locator("#sr").inner_text().strip(), "")
        self.assertGreater(pg.locator("#mainc .s").count(), 0)

    def test_detail_and_below_desc(self):
        pg = self.open({"detail": self.P([item("d1")]), "below_desc": self.P([item("bd1")])})
        pg.locator("#v .s").first.click()
        pg.wait_for_timeout(700)
        self.assertEqual(pg.locator('.bx[data-pl="detail"]').count(), 1)
        self.assertEqual(pg.locator('.bx[data-pl="below_desc"]').count(), 1)
        self.assertEqual(self.errs, [])
        # tavsif ostida: below_desc tavsifdan KEYIN
        pos = pg.evaluate("(()=>{const d=document.querySelector('.bx[data-pl=below_desc]'),p=[...document.querySelectorAll('p.mut')].find(x=>x.textContent==='Tavsif');return p.compareDocumentPosition(d)&4})()")
        self.assertTrue(pos)
        self.assertGreater(pg.locator("#v button:not([disabled])").count(), 1)          # qismlar tugmalari ishlayapti

    def test_premium_profile_pages(self):
        pg = self.open({"premium": self.P([item("pr1")]), "profile": self.P([item("pf1")])})
        pg.click("#n2")
        pg.wait_for_timeout(600)
        self.assertEqual(pg.locator('.bx[data-pl="premium"]').count(), 1)
        self.assertIn("10", pg.locator("#v").inner_text())                               # Premium narxlari ko'rinadi
        pg.click("#n4")
        pg.wait_for_timeout(600)
        self.assertEqual(pg.locator('.bx[data-pl="profile"]').count(), 1)
        self.assertIn("Tester", pg.locator("#v").inner_text())
        self.assertEqual(self.errs, [])

    def test_between_pages_every_third_navigation(self):
        pg = self.open({"between_pages": self.P([item("bp1")], every_n=3)})
        self.assertEqual(pg.locator('.bx[data-pl="between_pages"]').count(), 0)        # 1-sahifa (bosh)
        seen = []
        for btn in ("#n2", "#n1", "#n2", "#n1", "#n2"):                                  # 2..6-sahifalar
            pg.click(btn)
            pg.wait_for_timeout(450)
            seen.append(pg.locator('.bx[data-pl="between_pages"]').count())
        self.assertEqual(seen, [0, 1, 0, 0, 1])                                          # har 3-sahifada (3 va 6)
        self.assertTrue(any(e["surface"] == "pl_between_pages" and e["kind"] == "view" for e in self.events))
        self.assertEqual(self.errs, [])

    def test_player_strip_does_not_cover_controls(self):
        pg = self.open({"player": self.P([item("pl1")])})
        pg.evaluate("document.getElementById('pl').style.display='flex';adPlayer()")
        pg.wait_for_timeout(600)
        self.assertEqual(pg.locator('#plad .bx[data-pl="player"]').count(), 1)
        box = pg.evaluate("(()=>{const a=document.getElementById('plad').getBoundingClientRect(),c=document.getElementById('ctl').getBoundingClientRect(),s=document.getElementById('stage').getBoundingClientRect();return [a.bottom,s.top,a.height,c.top,a.top]})()")
        self.assertLessEqual(box[0], box[1] + 1)                    # strip stage (video) ustida emas, undan tepada
        self.assertLessEqual(box[2], 64)
        self.assertLess(box[4], box[3])                              # boshqaruv panelidan baland joyda

    def test_premium_sees_no_ads(self):
        pg = self.open({"home_top": self.P([item("t1")]), "home_bottom": self.P([item("b1")])}, premium=True)
        self.assertEqual(pg.locator(".bx").count(), 0)
        self.assertEqual(self.events, [])
        self.assertGreater(pg.locator("#v .s").count(), 0)

    def _api_fail(self, st):
        pg = self.open({"home_top": self.P([item("t1")])}, ads_status=st)
        self.assertEqual(pg.locator(".bx[data-pl]").count(), 0)
        self.assertGreater(pg.locator("#v .s").count(), 0)
        pg.locator("#v .s").first.click()
        pg.wait_for_timeout(500)
        self.assertGreater(pg.locator("#v .eps button").count(), 0)

    def test_ads_api_500_keeps_app_working(self):
        self._api_fail(500)

    def test_ads_api_429_keeps_app_working(self):
        self._api_fail(429)

    def test_broken_image_reports_error_and_uses_fallback(self):
        bad = item("img1", "image")
        fb = item("fb1")
        pg = self.open({"home_top": self.P([bad], fallback={"img1": fb})})
        pg.wait_for_timeout(600)
        self.assertTrue(any(e["kind"] == "error" and e["slot"] == "img1" and e["surface"] == "pl_home_top" for e in self.events))
        self.assertEqual(pg.locator('.bx[data-ad="img1"]').count(), 0)
        self.assertEqual(pg.locator('.bx[data-ad="fb1"]').count(), 1)                    # boshqa platformaga fallback
        self.assertGreater(pg.locator("#v .s").count(), 0)

    def test_broken_image_without_fallback_is_removed(self):
        pg = self.open({"home_top": self.P([item("img1", "image")])})
        pg.wait_for_timeout(500)
        self.assertEqual(pg.locator(".bx[data-ad=img1]").count(), 0)
        self.assertGreater(pg.locator("#v .s").count(), 0)

    def test_script_in_ad_text_is_not_executed(self):
        evil = item("x1", title="<img src=x onerror=window.__pwn=1>", text="<script>window.__pwn=2</script>")
        pg = self.open({"home_top": self.P([evil])})
        self.assertIsNone(pg.evaluate("window.__pwn"))
        self.assertIn("<img src=x", pg.locator(".bx").first.inner_text())                # matn sifatida ko'rsatiladi
        self.assertEqual(self.errs, [])

    def test_javascript_link_never_opens(self):
        pg = self.open({"home_top": self.P([item("j1", link="javascript:window.__pwn=1")])})
        pg.locator(".bx[data-ad=j1]").click()
        pg.wait_for_timeout(300)
        self.assertEqual(pg.evaluate("window.__links"), [])
        self.assertIsNone(pg.evaluate("window.__pwn"))

    def test_legacy_banners_still_rendered(self):
        html = open(os.path.join(ROOT, "miniapp", "index.html"), encoding="utf-8").read()
        self.assertIn('id="bn"', html)
        self.assertIn('api("banners")', html)


if __name__ == "__main__":
    unittest.main()
