import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import skill_vault as sv


def mk(name="a", desc="做一件具体的事情并验证结果", triggers=None,
       excludes=None, verified=3, **kw):
    m = {"name": name, "description": desc,
         "triggers": ["做事"] if triggers is None else triggers, "excludes": ["别的事"] if excludes is None else excludes,
         "verified": verified, "uses": 0, "last_used": "", "status": "active",
         "body": "steps"}
    m.update(kw)
    return m


class TestParse(unittest.TestCase):
    def test_roundtrip(self):
        m = mk()
        back = sv.parse_skill(sv.render_skill(m))
        self.assertEqual(back["name"], "a")
        self.assertEqual(back["triggers"], ["做事"])
        self.assertEqual(back["verified"], 3)

    def test_bad_frontmatter(self):
        with self.assertRaises(ValueError):
            sv.parse_skill("no fence here")


class TestAdmission(unittest.TestCase):
    def test_verified_gate(self):
        errs = sv.admission_errors(mk(verified=1), [])
        self.assertTrue(any("verified" in e for e in errs))

    def test_missing_excludes(self):
        errs = sv.admission_errors(mk(excludes=[]), [])
        self.assertTrue(any("excludes" in e for e in errs))

    def test_duplicate_blocked(self):
        a = mk(name="a")
        b = mk(name="b")
        errs = sv.admission_errors(b, [a])
        self.assertTrue(any("duplicate" in e or "conflict" in e for e in errs))

    def test_ok(self):
        self.assertEqual(sv.admission_errors(mk(), []), [])


class TestRoute(unittest.TestCase):
    def test_trigger_wins(self):
        skills = [mk(name="dispatch", triggers=["派猛猛蹬", "抓资源"],
                     desc="派子代理抓资源清单"),
                  mk(name="audit", triggers=["审仓库"], desc="审查代码找问题")]
        hits = sv.route("派猛猛蹬抓资源", skills)
        self.assertEqual(hits[0][1]["name"], "dispatch")

    def test_exclude_penalty(self):
        s = mk(name="x", triggers=["抓资源"], excludes=["抓资源清单"],
               desc="抓资源但不做清单")
        self.assertEqual(sv.route("抓资源清单", [s]), [])
        # positive case must still hit (Gemini F-02)
        hits = sv.route("抓资源", [s])
        self.assertEqual(hits[0][1]["name"], "x")

    def test_exclude_hard_despite_triggers(self):
        s = mk(name="x", triggers=["派猛猛蹬", "抓资源"],
               excludes=["写代码改仓库"], desc="派猛猛蹬抓资源整理清单")
        self.assertEqual(sv.route("派猛猛蹬抓资源写代码改仓库", [s]), [])

    def test_archived_skipped(self):
        s = mk(name="x", triggers=["做事"], status="archived")
        self.assertEqual(sv.route("做事", [s]), [])


class TestRetire(unittest.TestCase):
    def test_stale(self):
        skills = [mk(name="old", last_used="2026-01-01"),
                  mk(name="new", last_used="2026-12-16"),
                  mk(name="fresh", last_used="", created_at="2026-12-17"),
                  mk(name="never-old", last_used="", created_at="2026-01-01"),
                  mk(name="nodate", last_used="", created_at=""),
                  mk(name="baddate", last_used="not-a-date")]
        names = [s["name"] for s, _ in sv.stale(skills, today=date(2026, 12, 17))]
        self.assertEqual(names, ["old", "never-old"])


if __name__ == "__main__":
    unittest.main()


class TestCLI(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = os.path.join(self.tmp.name, "vault")

    def tearDown(self):
        self.tmp.cleanup()

    def _src(self, text, fn="s.md"):
        p = os.path.join(self.tmp.name, fn)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    GOOD = ("---\nname: {name}\ndescription: 处理某类固定任务的标准步骤流程\n"
            "triggers: 做某事\nexcludes: 别的事\nverified: 2\n---\n1. step\n")

    def test_add_route_use_retire(self):
        src = self._src(self.GOOD.format(name="alpha"))
        self.assertEqual(sv.main(["--vault", self.vault, "add", src]), 0)
        # overwrite refused
        self.assertEqual(sv.main(["--vault", self.vault, "add", src]), 1)
        self.assertEqual(sv.main(["--vault", self.vault, "route", "做某事"]), 0)
        self.assertEqual(sv.main(["--vault", self.vault, "use", "alpha"]), 0)
        # fresh skill must not retire immediately
        self.assertEqual(sv.main(["--vault", self.vault, "retire", "--apply"]), 0)
        skills = sv.load_vault(self.vault)
        self.assertEqual(skills[0]["status"], "active")
        self.assertEqual(skills[0]["uses"], 1)

    def test_chinese_name(self):
        src = self._src(self.GOOD.format(name="抓资源技能"))
        self.assertEqual(sv.main(["--vault", self.vault, "add", src]), 0)
        self.assertEqual(sv.load_vault(self.vault)[0]["name"], "抓资源技能")

    def test_non_skill_md_skipped(self):
        os.makedirs(self.vault)
        with open(os.path.join(self.vault, "README.md"), "w") as f:
            f.write("# notes\n")
        self.assertEqual(sv.main(["--vault", self.vault, "list"]), 0)

    def test_symlink_skipped(self):
        os.makedirs(self.vault)
        outside = self._src(self.GOOD.format(name="victim"), "outside.md")
        os.symlink(outside, os.path.join(self.vault, "alias.md"))
        self.assertEqual(sv.load_vault(self.vault), [])


class TestMengFixes(unittest.TestCase):
    def test_duplicate_triggers_rejected(self):
        errs = sv.admission_errors(mk(triggers=["审查", "审查"]), [])
        self.assertTrue(any("duplicate triggers" in e for e in errs))

    def test_trigger_score_capped(self):
        s = mk(name="x", triggers=["审查", "审查代码", "代码审查", "审代码"],
               desc="审查代码找问题并验证")
        hits = sv.route("审查代码", [s])
        self.assertLessEqual(hits[0][0], sv.TRIGGER_SCORE_CAP + 1.0)

    def test_weak_match_no_route(self):
        s = mk(name="x", triggers=["完全无关的触发"], desc="处理某件具体的事情")
        self.assertEqual(sv.route("具体", [s]), [])

    def test_candidate_does_not_route(self):
        s = mk(name="x", triggers=["做事"], status="candidate")
        self.assertEqual(sv.route("做事", [s]), [])


class TestRound3(unittest.TestCase):
    def test_candidate_blocks_duplicate(self):
        cand = mk(name="c1", status="candidate")
        errs = sv.admission_errors(mk(name="c2"), [cand])
        self.assertTrue(errs)

    def test_trigger_variant_conflict(self):
        a = mk(name="a", triggers=["审 仓库"])
        errs = sv.admission_errors(mk(name="b", triggers=["审仓库"]), [a])
        self.assertTrue(any("conflict" in e for e in errs))

    def test_restore_refreshes_and_checks(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            vault = os.path.join(d, "vault")
            src = os.path.join(d, "s.md")
            with open(src, "w", encoding="utf-8") as f:
                f.write("---\nname: alpha\ndescription: 处理某类固定任务的标准步骤流程\n"
                        "triggers: 做某事\nexcludes: 别的事\nverified: 0\n"
                        "last_used: 2020-01-01\n---\n1. step\n")
            self.assertEqual(sv.main(["--vault", vault, "add", src, "--force"]), 0)
            self.assertEqual(sv.load_vault(vault)[0]["status"], "candidate")
            self.assertEqual(sv.main(["--vault", vault, "restore", "alpha"]), 0)
            s = sv.load_vault(vault)[0]
            self.assertEqual(s["status"], "active")
            self.assertEqual(s["last_used"], date.today().isoformat())
