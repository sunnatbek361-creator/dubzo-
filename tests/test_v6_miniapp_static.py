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

    def test_api_helper_has_timeout_or_error_path(self):
        m = re.search(r"(?:async\s+)?function\s+api\b[\s\S]{0,900}", HTML) or re.search(r"const\s+api\s*=[\s\S]{0,900}", HTML)
        self.assertIsNotNone(m, "api() yordamchisi topilmadi")
        self.assertRegex(m.group(0), r"catch|\.ok|status")           # xato yo'li bor (cheksiz loading emas)


if __name__ == "__main__":
    unittest.main()
