"""What scripts/guard.py counts as changed and as not covered."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import guard

DIFF = """diff --git a/src/spoolman_for_orcaslicer/sync.py b/src/spoolman_for_orcaslicer/sync.py
--- a/src/spoolman_for_orcaslicer/sync.py
+++ b/src/spoolman_for_orcaslicer/sync.py
@@ -10,0 +11,2 @@ class Report:
+    a = 1
+    b = 2
@@ -40 +42 @@ def sync(self):
-    old
+    new
@@ -50,3 +51,0 @@ def gone(self):
diff --git a/src/spoolman_for_orcaslicer/new.py b/src/spoolman_for_orcaslicer/new.py
new file mode 100644
--- /dev/null
+++ b/src/spoolman_for_orcaslicer/new.py
@@ -0,0 +1,3 @@
+x = 1
+y = 2
+z = 3
diff --git a/src/spoolman_for_orcaslicer/old.py b/src/spoolman_for_orcaslicer/old.py
deleted file mode 100644
--- a/src/spoolman_for_orcaslicer/old.py
+++ /dev/null
@@ -1,2 +0,0 @@
-x = 1
-y = 2
"""


class Guard(unittest.TestCase):
    def test_changed_lines(self):
        self.assertEqual(
            guard.changed_lines(DIFF),
            {"src/spoolman_for_orcaslicer/sync.py": {11, 12, 42}, "src/spoolman_for_orcaslicer/new.py": {1, 2, 3}},
        )

    def test_uncovered(self):
        report = {"files": {"src/spoolman_for_orcaslicer/sync.py": {"missing_lines": [12, 99]}}}
        self.assertEqual(
            guard.uncovered(guard.changed_lines(DIFF), report),
            # A module no test loads is uncovered as a whole; comments and blank lines aren't in missing_lines.
            {"src/spoolman_for_orcaslicer/sync.py": [12], "src/spoolman_for_orcaslicer/new.py": [1, 2, 3]},
        )


if __name__ == "__main__":
    unittest.main()
