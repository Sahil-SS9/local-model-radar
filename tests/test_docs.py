"""The README and guides: every link resolves, and nothing private or internal is published."""
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = [ROOT / "README.md", ROOT / "page" / "README.md", *sorted((ROOT / "docs").glob("*.md"))]


def anchors(text):
    heads = re.findall(r"^#+ (.+)$", re.sub(r"^```.*?^```", "", text, flags=re.M | re.S), re.M)
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in heads}


class DocsTests(unittest.TestCase):
    def test_every_relative_link_and_image_resolves(self):
        for doc in DOCS:
            for link in re.findall(r"\]\(([^)\s]+)\)", doc.read_text()):
                if re.match(r"[a-z]+:", link):
                    continue
                path, _, anchor = link.partition("#")
                target = (doc.parent / path).resolve() if path else doc
                with self.subTest(doc=doc.name, link=link):
                    self.assertTrue(target.exists())
                    if anchor:
                        self.assertIn(anchor, anchors(target.read_text()))

    def test_the_readme_links_every_guide(self):
        text = (ROOT / "README.md").read_text()
        for guide in (ROOT / "docs").glob("*.md"):
            self.assertIn(f"(docs/{guide.name})", text)

    def test_the_folders_the_readme_lists_exist(self):
        block = re.search(r"## Repository layout\n\n```text\n(.*?)```", (ROOT / "README.md").read_text(), re.S)[1]
        for line in block.splitlines():
            self.assertTrue((ROOT / line.split()[0]).is_dir(), line)

    def test_hermes_steps_write_where_the_plugin_reads(self):
        for doc in ("README.md", "docs/setup.md"):
            text = (ROOT / doc).read_text()
            self.assertIn('data="$home/plugin-data/model-radar"', text, doc)
            self.assertIn('--state "$data/state" daily --publish "$data/page"', text, doc)
            self.assertIn('--name "Model Radar daily"', text, doc)

    def test_no_home_folder_of_a_real_user_is_published(self):
        try:
            names = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("not a git checkout")
        for name in names.split():
            path = ROOT / name
            if path.suffix in (".py", ".md", ".js", ".json", ".yaml", ".html", ".css") and path.exists():
                found = set(re.findall(r"/home/([a-z][a-z0-9_-]*)/", path.read_text()))
                self.assertLessEqual(found, {"me", "user", "you", "someone", "example", "alice", "x"}, name)


if __name__ == "__main__":
    unittest.main()
