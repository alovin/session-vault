import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import session_vault as sv


def write_session(root: Path, rel: str, records) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    return p


REC = [
    {"type": "user", "timestamp": "2026-11-01T10:00:00Z",
     "message": {"role": "user", "content": "fix the flaky retry test"}},
    {"type": "assistant", "timestamp": "2026-11-01T10:01:00Z",
     "message": {"role": "assistant", "content": [{"type": "text", "text": "The retry used a fixed sleep; switched to backoff."}]}},
]


class VaultTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.src, self.vault = base / "src", base / "vault"
        write_session(self.src, "proj-a/aaa-111.jsonl", REC)
        write_session(self.src, "proj-b/bbb-222.jsonl", REC[:1])

    def tearDown(self):
        self.tmp.cleanup()

    def archive(self, *extra):
        return sv.main(["archive", "--src", str(self.src), "--vault", str(self.vault), *extra])

    def test_archive_and_manifest(self):
        self.assertEqual(self.archive(), 0)
        self.assertTrue((self.vault / "proj-a/aaa-111.jsonl").exists())
        manifest = json.loads((self.vault / "manifest.json").read_text())
        self.assertEqual(len(manifest["files"]), 2)
        self.assertEqual(self.archive(), 0)  # idempotent

    def test_archive_never_shrinks(self):
        self.archive()
        write_session(self.src, "proj-a/aaa-111.jsonl", REC[:1])  # truncated source
        self.archive()
        archived = (self.vault / "proj-a/aaa-111.jsonl").read_text()
        self.assertIn("backoff", archived)
        self.archive("--force")
        self.assertNotIn("backoff", (self.vault / "proj-a/aaa-111.jsonl").read_text())

    def test_search(self):
        self.archive()
        self.assertEqual(sv.main(["search", "BACKOFF", "--vault", str(self.vault)]), 0)
        self.assertEqual(sv.main(["search", "no-such-term-xyz", "--vault", str(self.vault)]), 1)

    def test_list_and_stats(self):
        self.archive()
        self.assertEqual(sv.main(["list", "--vault", str(self.vault), "--json"]), 0)
        self.assertEqual(sv.main(["stats", "--vault", str(self.vault), "--json"]), 0)
        info = sv.session_info(self.vault / "proj-a/aaa-111.jsonl", self.vault)
        self.assertEqual(info["lines"], 2)
        self.assertIn("flaky retry", info["first_user"])

    def test_restore(self):
        self.archive()
        dest = Path(self.tmp.name) / "restored"
        self.assertEqual(sv.main(["restore", "aaa-111", "--vault", str(self.vault), "--to", str(dest)]), 0)
        self.assertTrue((dest / "proj-a/aaa-111.jsonl").exists())
        # identical restore is a no-op success
        self.assertEqual(sv.main(["restore", "aaa-111", "--vault", str(self.vault), "--to", str(dest)]), 0)
        # differing file is protected without --force
        (dest / "proj-a/aaa-111.jsonl").write_text("{}\n")
        self.assertEqual(sv.main(["restore", "aaa-111", "--vault", str(self.vault), "--to", str(dest)]), 1)
        self.assertEqual(sv.main(["restore", "aaa-111", "--vault", str(self.vault), "--to", str(dest), "--force"]), 0)
        self.assertEqual(sv.main(["restore", "missing", "--vault", str(self.vault), "--to", str(dest)]), 2)

    def test_extract_text_shapes(self):
        self.assertEqual(sv.extract_text(REC[0]), "fix the flaky retry test")
        self.assertIn("backoff", sv.extract_text(REC[1]))
        self.assertEqual(sv.extract_text({"summary": "s"}), "s")
        self.assertEqual(sv.extract_text({"type": "system"}), "")

    def test_missing_source(self):
        self.assertEqual(sv.main(["archive", "--src", "/nonexistent-xyz", "--vault", str(self.vault)]), 2)


if __name__ == "__main__":
    unittest.main()
