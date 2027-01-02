"""v6.23 — baza/papkalar Railway va Render'da (va lokalda) O'ZI yaratiladi. Platformalar SIMULYATSIYA qilinadi (muhit o'zgaruvchilari bilan); haqiqiy Railway/Render'da ishga tushirilmagan."""
import json, os, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLEAN = ("DB_PATH", "STORAGE_DIR", "TTS_CACHE_DIR", "HF_HOME", "DATA_DIR", "RAILWAY_ENVIRONMENT", "RAILWAY_PROJECT_ID", "RAILWAY_VOLUME_MOUNT_PATH",
         "RENDER", "RENDER_SERVICE_ID", "RENDER_EXTERNAL_URL")
CODE = ("import json,os,sys;sys.path.insert(0,%r);os.environ.setdefault('BOT_TOKEN','1:x')\n"
        "import db,datadir\n"
        "t=[r['name'] for r in db._x(\"SELECT name FROM sqlite_master WHERE type='table'\",(),'all')]\n"
        "db.set_setting('probe','1')\n"
        "print(json.dumps({'db':os.path.abspath(db.DB_PATH),'storage':os.environ.get('STORAGE_DIR'),'tts':os.environ.get('TTS_CACHE_DIR'),'tables':len(t),'platform':datadir.platform()}))" % ROOT)


def run(env_extra, cwd):
    env = {k: v for k, v in os.environ.items() if k not in CLEAN}
    env.update(env_extra)
    r = subprocess.run([sys.executable, "-c", CODE], env=env, cwd=cwd, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-600:]
    return json.loads(r.stdout.strip().splitlines()[-1])


class DataDir(unittest.TestCase):
    def test_railway_volume_autocreates_db_and_folders(self):
        with tempfile.TemporaryDirectory() as cwd, tempfile.TemporaryDirectory() as vol:
            r = run({"RAILWAY_ENVIRONMENT": "production", "RAILWAY_VOLUME_MOUNT_PATH": vol}, cwd)
            self.assertEqual(r["platform"], "railway")
            self.assertEqual(r["db"], os.path.join(vol, "dubzo.db"))
            self.assertTrue(os.path.isfile(os.path.join(vol, "dubzo.db")))
            self.assertGreater(r["tables"], 10)                                                  # jadvallar o'zi yaratildi
            for sub in ("storage/ads", "storage/posters", "storage/checkpoints", "tts_cache"):
                self.assertTrue(os.path.isdir(os.path.join(vol, sub)), sub)

    def test_render_disk_is_detected(self):
        sys.path.insert(0, ROOT)
        import datadir
        real = os.path.isdir
        os.path.isdir = lambda p: True if p == "/var/data" else real(p)
        env = {k: os.environ.pop(k, None) for k in CLEAN}
        os.environ["RENDER"] = "true"
        try:
            self.assertEqual(datadir.platform(), "render")
            self.assertEqual(datadir.find_root(), ("/var/data", "Render disk"))
        finally:
            os.path.isdir = real
            os.environ.pop("RENDER", None)
            for k, v in env.items():
                if v is not None:
                    os.environ[k] = v

    def test_render_with_data_dir_creates_everything(self):
        with tempfile.TemporaryDirectory() as cwd, tempfile.TemporaryDirectory() as disk:
            r = run({"RENDER": "true", "DATA_DIR": os.path.join(disk, "nested", "deeper")}, cwd)    # hatto ota papka yo'q bo'lsa ham
            self.assertEqual(r["platform"], "render")
            self.assertTrue(os.path.isfile(r["db"]))
            self.assertTrue(os.path.isdir(r["storage"]) and os.path.isdir(r["tts"]))

    def test_explicit_db_path_is_respected_and_its_folder_created(self):
        with tempfile.TemporaryDirectory() as cwd:
            p = os.path.join(cwd, "a", "b", "my.db")
            r = run({"RAILWAY_ENVIRONMENT": "x", "DB_PATH": p}, cwd)
            self.assertEqual(r["db"], p)
            self.assertTrue(os.path.isfile(p))

    def test_existing_database_is_not_reset(self):
        with tempfile.TemporaryDirectory() as cwd, tempfile.TemporaryDirectory() as vol:
            env = {"RAILWAY_ENVIRONMENT": "x", "RAILWAY_VOLUME_MOUNT_PATH": vol}
            run(env, cwd)
            code2 = CODE.replace("db.set_setting('probe','1')", "print('PROBE', db.get_setting('probe'))")
            e = {k: v for k, v in os.environ.items() if k not in CLEAN}; e.update(env)
            r = subprocess.run([sys.executable, "-c", code2], env=e, cwd=cwd, capture_output=True, text=True, timeout=60)
            self.assertIn("PROBE 1", r.stdout)                                                   # qayta ishga tushganda ma'lumot saqlanadi

    def test_unwritable_root_falls_back_without_crashing(self):
        with tempfile.TemporaryDirectory() as cwd:
            r = run({"RENDER": "true", "DATA_DIR": "/proc/nonexistent_dubzo/x"}, cwd)
            self.assertTrue(os.path.isfile(r["db"]))
            self.assertTrue(os.path.realpath(r["db"]).startswith(os.path.realpath(cwd)))        # lokal ./data ga tushdi

    def test_local_default_unchanged(self):
        with tempfile.TemporaryDirectory() as cwd:
            r = run({}, cwd)
            self.assertEqual(r["platform"], "local")
            self.assertEqual(os.path.realpath(r["db"]), os.path.realpath(os.path.join(cwd, "dubzo.db")))   # eski standart (Termux/lokal) saqlandi

    def test_deploy_files_present(self):
        self.assertIn("mountPath: /var/data", open(os.path.join(ROOT, "render.yaml")).read())
        self.assertIn("ffmpeg", open(os.path.join(ROOT, "Dockerfile")).read())
        self.assertIn('"builder": "RAILPACK"', open(os.path.join(ROOT, "railway.json")).read())      # Railway konfiguratsiyasi o'zgarmadi


if __name__ == "__main__":
    unittest.main()
