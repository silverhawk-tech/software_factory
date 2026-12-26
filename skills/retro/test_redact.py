import json, os, re, subprocess, sys, tempfile, unittest
from pathlib import Path
R = Path(__file__).with_name("redact.py")
_TMP = tempfile.TemporaryDirectory()  # every temp dir of this file lives here and goes when the run ends
EMAIL, NAME, TOK = "jane.canary@example.test", "Zelda Canary", "ghp_" + "A1b2C3d4E5f6G7h8I9j0"
PHONE, URL = "+1 555 010 0199", "https://example.test/cb?token=zzcanary99&email=a@example.test"
LOG = f"""line1 mail {EMAIL} twice {EMAIL}
line2 token {TOK} and Bearer abcdefghijklmnop1234
line3 {NAME} wrote to /home/canaryuser/proj as canaryuser
-----BEGIN PRIVATE KEY-----
MIIBVgIBADANBgkqhkiG9w0BAQEFAASCFAKECANARYFAKECANARYFAKECANARYFAKECANARY
-----END PRIVATE KEY-----
line7 ok: lesson evidence here
line8 call {PHONE} or open {URL} plain https://example.test/docs
line9 db postgres://admin:pa55w0rd@db.example.test/app and https://example.test/cb?ref={TOK}&code=zzcode77 end
"""

class T(unittest.TestCase):
    def test_review_leaks(self):
        blob = '{"a":1,"b":"super_secret_99"}'
        cases = [
            [json.dumps({"token": "read"}), json.dumps({"credentials": '{"scope":"read","val":"super_secret_99"}'}), json.dumps({"output": '{"scope":"read","val":"super_secret_99"}'})],
            [json.dumps({"token": "read"}), json.dumps({"credentials": blob}), json.dumps({"output": '{"x":"read","y":' + blob + '}'})],
            [json.dumps({"token": "read"}), json.dumps({"credentials": blob}), '{"x":"read","y":' + blob + '}'],
            [json.dumps({"token": "read"}), json.dumps({"password": 'ad\\"super_secret_99'}), json.dumps({"msg": 'read"super_secret_99'})],
            ['{"token":"abc"}', '{"password":"abcsuper_secret_99"}', 'abc+1 555 010 0199super_secret_99'],
        ]
        escaped_key = '{"k":"foo\\/read_secret_99"}'
        nested_key = '{"k":"foo\\/super_secret_99"}'
        nested = '{"n":1234,' + json.dumps(nested_key) + ':1}'
        cases += [
            ['{"token":"read"}', '{"password":"foo/read_secret_99"}', json.dumps({escaped_key: 1})],
            ['{"token":"1234"}', '{"password":"foo/super_secret_99"}', json.dumps({"output": nested})],
            ['{"token":"read"}', '{"password":"12345678.50"}', '{"x":"read","n":12345678.50}'],
            ['{"token":"read"}', '{"password":"12345678.50"}', json.dumps({"output": '{"x":"read","n":12345678.50}'})],
            ['{"token":"read"}', '{"password":"12345678"}', '{"x":"read","n":12345678e15}'],
        ]
        for lines in cases:
            with self.subTest(lines=lines):
                d = tempfile.mkdtemp(dir=_TMP.name); os.mkdir(d + "/pub")
                Path(d + "/log").write_text("\n".join(lines) + "\n")
                r = subprocess.run([sys.executable, str(R), d + "/log", d + "/pub/red", d + "/map"], capture_output=True, text=True)
                out = Path(d + "/pub/red")
                self.assertNotEqual(r.returncode, 0)
                self.assertFalse(out.exists())
                self.assertNotIn("super_secret_99", r.stdout + r.stderr + (out.read_text() if out.exists() else ""))

    def test_overlapping_secrets(self):
        self.check_shared_value(['{"token":"read"}', '{"password":"adsecrettail"}', 'readsecrettail'], 'secrettail')
        self.check_shared_value(['{"token":"abcde"}', '{"password":"defgh"}', 'abcdefgh'], 'fgh')

    def test_multiline_hidden_by_short_secret(self):
        d = tempfile.mkdtemp(dir=_TMP.name); os.mkdir(d + "/pub")
        Path(d + "/log").write_text(json.dumps({"token": "read"}) + "\n" + json.dumps({"password": "zzfirst_read\nzzsecond_secret"}) + "\nzzfirst_read\nzzsecond_secret\n")
        r = subprocess.run([sys.executable, str(R), d + "/log", d + "/pub/red", d + "/map"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(Path(d + "/pub/red").exists())
        for part in ("zzfirst", "zzsecond_secret"): self.assertNotIn(part, r.stdout + r.stderr)

    def test_multiline_secret_refused(self):
        d = tempfile.mkdtemp(dir=_TMP.name); os.mkdir(d + "/pub")
        Path(d + "/log").write_text('{"password":"zzfirst\\nzzsecond"}\nzzfirst\nzzsecond\n')
        r = subprocess.run([sys.executable, str(R), d + "/log", d + "/pub/red", d + "/map"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(Path(d + "/pub/red").exists()); self.assertFalse(Path(d + "/map").exists())
        self.assertNotIn("zzfirst", r.stdout + r.stderr); self.assertNotIn("zzsecond", r.stdout + r.stderr)
        self.assertRegex(r.stderr, r"line\(s\) \d+")

    def check_shared_value(self, lines, value):
        d = tempfile.mkdtemp(dir=_TMP.name); os.mkdir(d + "/pub")
        Path(d + "/log").write_text("\n".join(lines) + "\n")
        r = subprocess.run([sys.executable, str(R), d + "/log", d + "/pub/red", d + "/map"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = Path(d + "/pub/red").read_text()
        self.assertNotIn(value, out)
        self.assertEqual(len(out.splitlines()), len(lines))
        for line in out.splitlines():
            if line.startswith("{"): json.loads(line)

    def test_token_common_word(self):
        self.check_shared_value(['{"token":"read"}', '{"text":"please read the file"}'], "read")

    def test_nested_secret_common_word(self):
        self.check_shared_value(['{"properties":{"password":{"type":"string"}}}', '{"text":"a string value"}'], "string")

    def test_shared_secret_everywhere(self):
        secret = "zebraSecretCanary"
        self.check_shared_value([f"before {secret}", json.dumps({"password": secret}), f"after {secret}", json.dumps({secret: json.dumps({"text": secret})})], secret)

    def test_refusal_reports_safe_origin(self):
        d = tempfile.mkdtemp(dir=_TMP.name); os.mkdir(d + "/pub")
        Path(d + "/log").write_text('{"password":"12345678"}\n{"n":12345678}\n')
        r = subprocess.run([sys.executable, str(R), d + "/log", d + "/pub/red", d + "/map"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("SECRET passw", r.stderr); self.assertIn("line(s) 2", r.stderr)
        self.assertNotIn("12345678", r.stdout + r.stderr)

    def test_short_secret_does_not_replace_other_text(self):
        d = tempfile.mkdtemp(dir=_TMP.name); os.mkdir(d + "/pub")
        Path(d + "/log").write_text('{"password":"a"}\nbanana\n')
        r = subprocess.run([sys.executable, str(R), d + "/log", d + "/pub/red", d + "/map"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("banana", Path(d + "/pub/red").read_text())

    def test_canaries(self):
        d = tempfile.mkdtemp(dir=_TMP.name); os.mkdir(d + "/pub"); src, out, mp = (f"{d}/log", f"{d}/pub/red", f"{d}/map")
        Path(src).write_text(LOG)
        env = dict(os.environ, HOME="/home/canaryuser", USER="canaryuser", RETRO_REDACT_NAMES="zelda canary")
        r = subprocess.run([sys.executable, str(R), src, out, mp], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        red = Path(out).read_text()
        for c in (EMAIL, TOK, "Zelda", "canaryuser", "MIIBVg", "abcdefghijklmnop", PHONE, "zzcanary99", "pa55w0rd", "zzcode77", "admin:"): self.assertNotIn(c, red)
        self.assertEqual(red.count("\n"), LOG.count("\n"))
        self.assertEqual(red.splitlines()[6], "line7 ok: lesson evidence here")
        self.assertEqual(red.splitlines()[7], "line8 call <PHONE_1> or open <URL_1> plain https://example.test/docs")
        self.assertEqual(red.splitlines()[8], "line9 db <SECRET_2>db.example.test/app and <URL_2> end")
        self.assertEqual(red.splitlines()[0].count("<EMAIL_1>"), 2)  # stable placeholder
        self.assertEqual(oct(os.stat(mp).st_mode & 0o777), "0o600")
        self.assertEqual(json.loads(Path(mp).read_text())["<EMAIL_1>"], EMAIL)
        self.assertEqual((r.stdout, r.stderr), ("", ""))  # silent on success

    def test_jsonl(self):  # the four round-2 cases, inside JSON-escaped strings
        d = tempfile.mkdtemp(dir=_TMP.name); os.mkdir(d + "/pub")
        lines = [json.dumps({"t": "run curl -H 'Cookie: sid=zzcookie11' x", "n": 1}),
                 json.dumps({"headers": {"cookie": "sid=zzcookie22", "authorization": "Token zztoken33"}}),
                 json.dumps({"t": "-----BEGIN PRIVATE KEY-----\nMIIBVgzzkey44\nabc"}),
                 json.dumps({"t": 'run --token="zzflag55" now and --password zzflag66'}),
                 json.dumps({"t": "wss://h.example.test/ws?token=zzurl77 and postgres://h.example.test/db?password=zzurl88"}),
                 json.dumps({"ok": "nothing secret here"}),
                 "plain line",
                 json.dumps({"zzkey@example.test": 1, "/home/canaryuser/zzdirkey": 2}),
                 json.dumps({"out": json.dumps({"authorization": "Token zzinner11", "cookie": "sid=zzinner22"})}),
                 json.dumps({"token": json.dumps({"value": "zzopaque44"})}),
                 json.dumps({"token": {"value": "zznest55", "more": ["zznest66", {"deep": "zznest77"}]}, "credentials": ["zznest88"]}),
                 json.dumps({"t": "POSTGRES://admin:p@zzpw33@localhost/app"})]
        src = f"{d}/log"; Path(src).write_text("\n".join(lines) + "\n")
        env = dict(os.environ, HOME="/home/canaryuser", USER="canaryuser", RETRO_REDACT_NAMES="")
        r = subprocess.run([sys.executable, str(R), src, f"{d}/pub/red", f"{d}/map"], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = Path(f"{d}/pub/red").read_text(); red = out.split("\n")
        for c in ("zzcookie", "zztoken", "zzkey", "MIIBVg", "zzflag", "zzurl", "canaryuser", "zzinner", "zzpw33", "zzkey@", "zzopaque", "zznest"): self.assertNotIn(c, out)
        self.assertEqual(len(red), len(lines) + 1)
        self.assertIn("localhost/app", out)  # only the credentials go, the host stays readable
        self.assertEqual(red[5], lines[5])  # untouched line is byte-identical
        for x in red[:5] + red[7:12]: json.loads(x)  # changed lines are still valid JSON

    def test_env_and_bare(self):
        sha, rnd = "a" * 20 + "b1" * 10, "Zx9Kq2Lm8Rt5Vw3Yc7Hn4Bp6Dg1Fj0Sa"
        lines = ["export DB_PASSWORD=zzenv11 and OPENAI_API_KEY='zzenv22' ok",
                 "STRIPE_SECRET=zzenv33",
                 "config: " + rnd,
                 f"key={rnd[::-1]} end",
                 f"commit: {sha} region asia-southeast1 PATH=/usr/bin SECRET_FILE_COUNT=3 PASS_ENABLED=true",
                 "path: /home/other/some/very/long/directory/name/for/something",
                 '{"api_key": "zzenv44"}',
                 'DOPPLER_TOKEN: zzenv55 and session_id=zzenv66 COOKIE=zzenv77',
                 'text {"password": "zzenv88"} done',
                 "ids: id=123e4567-e89b-12d3-a456-426614174000 v=1.2.3-rc.1 date: 2026-12-11 n=12345678 build=4f2a9c1",
                 "AUTH_MODE=on SESSION_COUNT=3 PASSWORD_MIN=12 monkey=banana",
                 "ERROR: DB_PASSWORD=zzpre11 then env: API_KEY=zzpre22",
                 'cmd="export DB_PASSWORD=zzpre33" db.password=zzpre44 process.env.OPENAI_API_KEY=zzpre55',
                 "commit: e6a00f1c9b3d4827a51e0f2c8d94b7a3c16e5082 key=e6a00f1c9b3d4827a51e0f2c8d94b7a3c16e5082"]
        d = tempfile.mkdtemp(dir=_TMP.name); os.mkdir(d + "/pub"); Path(d + "/log").write_text("\n".join(lines) + "\n")
        env = dict(os.environ, HOME="/home/canaryuser", USER="canaryuser", RETRO_REDACT_NAMES="")
        r = subprocess.run([sys.executable, str(R), d + "/log", d + "/pub/red", d + "/map"], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = Path(d + "/pub/red").read_text(); red = out.splitlines()
        for c in ("zzenv", "zzpre", rnd, rnd[::-1]): self.assertNotIn(c, out)
        self.assertEqual(red[0], "export DB_PASSWORD=<SECRET_1> and OPENAI_API_KEY='<SECRET_2>' ok")  # keys stay, values go
        self.assertEqual(len(red), len(lines))
        for keep in (sha, "asia-southeast1", "PATH=/usr/bin", "SECRET_FILE_COUNT=3", "PASS_ENABLED=true"): self.assertIn(keep, red[4])  # false-positive guards
        self.assertEqual(red[5], lines[5])
        self.assertTrue(re.match(r"DOPPLER_TOKEN: <SECRET_\d+> and session_id=<SECRET_\d+> ", red[7]))  # keys stay; COOKIE= is taken whole by the header pattern
        self.assertIn("<SECRET_", red[8]); self.assertTrue(red[8].startswith('text {"password": "<SECRET_'))
        self.assertEqual(red[9], lines[9])  # UUID, version, date, plain number, short hex stay byte-identical
        self.assertEqual(red[10], lines[10])
        self.assertTrue(red[11].startswith("ERROR: DB_PASSWORD=<SECRET_") and "env: API_KEY=<SECRET_" in red[11])
        self.assertTrue(red[12].startswith('cmd="export DB_PASSWORD=<SECRET_') and "db.password=<SECRET_" in red[12] and "process.env.OPENAI_API_KEY=<SECRET_" in red[12])
        self.assertIn("commit: e6a00f1c9b3d4827a51e0f2c8d94b7a3c16e5082", red[13])  # a real 40-hex SHA is never a bare secret  # short or non-secret values under secret-word keys (len < 4)

    def test_map_beside_output_refused(self):
        d = tempfile.mkdtemp(dir=_TMP.name); Path(d + "/log").write_text("x\n")
        r = subprocess.run([sys.executable, str(R), d + "/log", d + "/red", d + "/map"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0); self.assertFalse(Path(d + "/red").exists())

if __name__ == "__main__": unittest.main()
