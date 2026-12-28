"""Mini App: STATIK tekshiruv — har bir onclick/onchange ishlovchisi aniqlangan, har bir api("...") chaqiruvi serverda mavjud.
Bu Android Chrome / Telegram WebView'da qo'lda bosib ko'rish o'rnini BOSMAYDI."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HTML = open(os.path.join(ROOT, "miniapp", "index.html"), encoding="utf-8").read()
API = open(os.path.join(ROOT, "api.py"), encoding="utf-8").read()


def handlers():
    return set(re.findall(r"""on(?:click|change|input|submit)\s*=\s*["']([A-Za-z_$][\w$]*)\(""", HTML))


def defined():
    d = set(re.findall(r"(?:async\s+)?function\s+([A-Za-z_$][\w$]*)", HTML))
    d |= set(re.findall(r"(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>", HTML))
    d |= set(re.findall(r"(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?function", HTML))
    d |= set(re.findall(r"window\.([A-Za-z_$][\w$]*)\s*=", HTML))
    return d


def api_calls():
    out = set()
    for m in re.finditer(r"""\bapi\(\s*(["'`])((?:(?!\1).)*)\1""", HTML):
        p = m.group(2).split("?")[0]
        p = re.sub(r"\$\{[^}]*\}", "{x}", p)
        out.add(p)
    return out


def routes():
    rs = []
    for m in re.finditer(r"""@app\.(get|post|put|delete)\(\s*["']/api/([^"']*)["']""", API):
        rs.append(re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", m.group(2)) + "$"))
    return rs


class MiniAppStatic(unittest.TestCase):
    def test_every_handler_defined(self):
        missing = sorted(h for h in handlers() if h not in defined())
        self.assertEqual(missing, [], f"aniqlanmagan ishlovchilar: {missing}")

    def test_every_api_call_has_route(self):
        rs = routes()
        bad = []
        for p in sorted(api_calls()):
            probe = p + "1" if p.endswith("/") else p            # "series/" + id
            probe = probe.replace("{x}", "1")
            if not any(r.match(probe) for r in rs):
                bad.append(p)
        self.assertEqual(bad, [], f"serverda yo'q endpointlar: {bad}")

    def test_no_dead_buttons(self):
        """Bo'sh onclick yoki javascript:void bilan 'ko'rinish uchun' tugmalar bo'lmasin."""
        self.assertNotRegex(HTML, r"""onclick\s*=\s*["']\s*["']""")
        self.assertNotIn("javascript:void", HTML)

    def test_home_button_everywhere(self):
        self.assertIn("function goHome", HTML)
        self.assertRegex(HTML, r'id="hb"[^>]*onclick="goHome\(\)"')            # sarlavha: har ekranda
        self.assertRegex(HTML, r'id="bhome"[^>]*|onclick="goHome\(\)" id="bhome"')  # pleyer paneli
        self.assertGreaterEqual(HTML.count('onclick="goHome()"'), 3)             # sarlavha + pleyer + serial sahifasi
        self.assertIn("BackButton.onClick(goHome)", HTML)                       # Telegram "orqaga" tugmasi

    def test_api_helper_has_timeout_or_error_path(self):
        m = re.search(r"(?:async\s+)?function\s+api\b[\s\S]{0,900}", HTML) or re.search(r"const\s+api\s*=[\s\S]{0,900}", HTML)
        self.assertIsNotNone(m, "api() yordamchisi topilmadi")
        self.assertRegex(m.group(0), r"catch|\.ok|status")           # xato yo'li bor (cheksiz loading emas)


if __name__ == "__main__":
    unittest.main()


class SponsorWebViewStatic(unittest.TestCase):
    """Sponsor pleyer kodi (STATIK). Haqiqiy Android Telegram WebView'da ijro BLOCKED — qurilma kerak."""
    def body(self):
        a = HTML.index("function runSponsor(")
        return HTML[a:HTML.index("function runStatic(")]

    def test_attributes_and_events(self):
        b = self.body()
        for needle in ('"webkit-playsinline"', '"playsinline"', "v.onplaying", "v.onended", "v.onerror", "showTap", "v.muted=true",
                       'clog("sp_timeout"', "guard=setTimeout"):
            self.assertIn(needle, b, needle)

    def test_error_and_end_are_single_shot(self):
        b = self.body()
        self.assertIn("if(done)return;done=true", b)              # takroriy ended/error/skip bir marta
        self.assertIn("v.onerror=()=>{", b)
        self.assertRegex(b, r"onerror=\(\)=>\{[^}]*fin\(false\)")      # xato — kutib qolmaydi
        self.assertIn('$("vid").pause()', b)                      # asosiy video bilan bir vaqtda emas


class CommandGuardStatic(unittest.TestCase):
    """Bot buyruqlari: STATIK tekshiruv — admin buyruqlari faqat admin filtri ostida (aiogram yo'q — haqiqiy bot sinovi BLOCKED)."""
    PUBLIC = {"start", "cancel", "ref", "help", "dublink", "ytdub"}   # dublink/ytdub: ruxsat ichkarida cfg.dub_allowed + huquq darvozasi bilan tekshiriladi (test_v618_fix)

    def _src(self, n):
        return open(os.path.join(ROOT, n), encoding="utf-8").read()

    def test_admin_router_has_filters(self):
        a = self._src("admin.py")
        self.assertIn("router.message.filter(IsAdmin())", a)
        self.assertIn("router.callback_query.filter(IsAdmin())", a)
        t = self._src("tts_admin.py")
        self.assertRegex(t, r"router\.message\.filter\(")

    def test_main_dp_admin_commands_filtered(self):
        m = self._src("main.py")
        for mt in re.finditer(r'@dp\.message\(Command\("(\w+)"\)(.*)\)\n', m):
            if mt.group(1) in self.PUBLIC:
                continue
            self.assertIn("IsAdmin()", mt.group(2), f"/{mt.group(1)} admin filtrisiz")

    def test_all_required_commands_exist(self):
        src = "\n".join(self._src(n) for n in ("main.py", "admin.py", "tts_admin.py"))
        for c in ("admin", "newseries", "series", "requests", "done", "plan", "grant", "revoke", "set", "mode", "webhook",
                  "sponsors", "sponsordel", "restorevideos", "reindex", "lib", "bkch", "importkeys", "import", "importstatus"):
            self.assertIsNotNone(re.search(r'Command\([^)]*"%s"' % c, src), f"/{c} yo'q")
        self.assertIn("CommandStart()", src)
