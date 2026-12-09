import os
import unittest

from tests import helpers  # noqa: F401
import db
import tts
from tts import keystore
from tts.settings import Env, load_gapi_accounts, load_voicelab_accounts, load_elevenlabs_accounts


class KeystoreTests(unittest.TestCase):
    def setUp(self):
        for n in keystore.allowed_names():
            db.set_setting("sec_" + n.lower(), "")
        db.set_setting("groq_api_key", "")

    def test_setkey_service_and_number_to_env_name(self):
        self.assertEqual(keystore.env_name("gapi", 2), "GAPI_API_TOKEN_2")
        self.assertEqual(keystore.env_name("VoiceLab", "5"), "VOICELAB_API_KEY_5")
        self.assertEqual(keystore.env_name("gemini", 2), "GEMINI_API_KEY_2")
        self.assertEqual(keystore.env_name("groq"), "GROQ_API_KEY")
        self.assertEqual(keystore.env_name("elevenlabs_api_key_3"), "ELEVENLABS_API_KEY_3")
        for bad in (("gapi", 0), ("gapi", "x"), ("gemini", 3), ("zzz", 1), ("bot_token", 1)):
            with self.assertRaises(ValueError):
                keystore.env_name(*bad)

    def test_reply_never_contains_the_key(self):
        key = "gapi_SECRETVALUE_0123456789abcdef"
        for fn, arg in ((keystore.cmd_setkey, f"gapi 1 {key}"), (keystore.cmd_setkey, f"gapi 99 {key}"),
                        (keystore.cmd_import, f"GAPI_API_TOKEN_2={key}\nBOT_TOKEN=123:abc"), (keystore.cmd_delkey, "gapi 1")):
            self.assertNotIn(key, fn(db, arg))
        self.assertNotIn(key, keystore.cmd_keys(db, {}))

    def test_bot_key_reaches_settings_and_overrides_env(self):
        keystore.cmd_setkey(db, "gapi 1 gapi_from_bot_token_111111")
        env = Env(env={"GAPI_API_TOKEN_1": "gapi_from_env_token_222222", "GAPI_API_TOKEN_2": "gapi_env_two_token_3333"},
                  secrets=keystore.apply_for_env(Env, db))
        accs = load_gapi_accounts(env)
        self.assertEqual([a.token.reveal() for a in accs][0], "gapi_from_bot_token_111111")
        self.assertEqual(len(accs), 2)
        keystore.cmd_delkey(db, "gapi 1")
        self.assertEqual(load_gapi_accounts(env)[0].token.reveal(), "gapi_from_env_token_222222")

    def test_import_block_parses_env_text_and_ignores_other_names(self):
        block = """# izoh
BOT_TOKEN=9021200458:AAHPsomethingsomethingsomething
GAPI_API_TOKEN_1=gapi_aaaaaaaaaaaa_bbbbbbbbbbbbbbbbbbbb
VOICELAB_API_KEY_2 = "vlk_cccccccccccccccccccc"
GROQ_API_KEY=gsk_dddddddddddddddddddd
GEMINI_API_KEY_1=AQ.eeeeeeeeeeeeeeeeeeee
ELEVENLABS_API_KEY_1=short
WEBAPP_URL=https://x.up.railway.app"""
        msg = keystore.cmd_import(db, block)
        self.assertIn("4 ta kalit saqlandi", msg)
        self.assertIn("ELEVENLABS_API_KEY_1", msg)           # qiymati noto'g'ri: e'tiborsiz
        self.assertEqual(db.get_setting("sec_voicelab_api_key_2"), "vlk_cccccccccccccccccccc")
        self.assertEqual(db.get_setting("groq_api_key"), "gsk_dddddddddddddddddddd")   # mavjud kod shu yerdan o'qiydi
        self.assertEqual(db.get_setting("sec_bot_token"), None)

    def test_manager_uses_bot_keys_and_reset_rebuilds(self):
        keystore.cmd_import(db, "VOICELAB_API_KEY_1=vlk_aaaaaaaaaaaaaaaaaaaa\nVOICELAB_API_KEY_2=vlk_bbbbbbbbbbbbbbbbbbbb\nGAPI_API_TOKEN_3=gapi_ccccccccccccc_dddddddddddd")
        os.environ.pop("TTS_ENGINE", None)
        tts.reset_manager()
        m = tts.get_manager()
        configured = sorted(n for n, p in m.providers.items() if p.configured() and n != "edge")
        self.assertEqual(configured, ["gapi_3", "voicelab_1", "voicelab_2"])
        self.assertTrue(tts.engine_active(db))
        tts.reset_manager()

    def test_gemini_reads_bot_keys(self):
        keystore.cmd_setkey(db, "gemini 1 AQ.aaaaaaaaaaaaaaaaaaaaaaaa")
        import config
        self.assertEqual(config.secret("GEMINI_API_KEY_1"), "AQ.aaaaaaaaaaaaaaaaaaaaaaaa")

    def test_keys_status_shows_source_only(self):
        keystore.cmd_setkey(db, "voicelab 1 vlk_aaaaaaaaaaaaaaaaaaaa")
        txt = keystore.cmd_keys(db, {"GAPI_API_TOKEN_1": "x" * 20})
        self.assertIn("VOICELAB_API_KEY_1: 🤖 bot", txt)
        self.assertIn("GAPI_API_TOKEN_1: 📄 env", txt)
        self.assertIn("GAPI_API_TOKEN_2: —", txt)
        self.assertNotIn("aaaaaaaa", txt)

    def test_usage_and_invalid_inputs(self):
        self.assertIn("Foydalanish", keystore.cmd_setkey(db, ""))
        self.assertIn("❌", keystore.cmd_setkey(db, "gapi 1 short"))
        self.assertIn("❌", keystore.cmd_setkey(db, "bot_token 1 123456789:abcdefghijklmnop"))
        self.assertIn("Foydalanish", keystore.cmd_import(db, "  "))


if __name__ == "__main__":
    unittest.main()
