import json
import unittest
from sentinel_security.core import (inventory, osv_fingerprints, semgrep_fingerprints,
    secret_fingerprints, public_summary, REQUIREMENTS)


def pins():
    return {REQUIREMENTS[0]: "Example==1.2.3\n", REQUIREMENTS[1]: "Example[extra]==1.2.3\nclean==2.0.0"}


def osv():
    def package(name, version):
        return {"package": {"name": name, "version": version, "ecosystem": "PyPI"}}
    affected = package("Example", "1.2.3")
    affected.update(vulnerabilities=[{"id": "CVE-2026-12345"}, {"id": "GHSA-abcd-a123-b234"}],
                    groups=[{"ids": ["CVE-2026-12345", "GHSA-abcd-a123-b234"], "aliases": ["CVE-2026-12345"]}])
    return {"results": [
        {"source": {"path": REQUIREMENTS[0], "type": "lockfile"}, "packages": [affected]},
        {"source": {"path": REQUIREMENTS[1], "type": "lockfile"}, "packages": [affected, package("clean", "2.0.0")]},
    ]}


class Tests(unittest.TestCase):
    def test_direct_pin_inventory(self):
        self.assertEqual(len(set.union(*inventory(pins()).values())), 2)

    def test_reject_unpinned_or_remote(self):
        for value in ("example>=1.0", "-r other.txt", "x @ https://example.invalid"):
            bad = pins()
            bad[REQUIREMENTS[0]] = value
            with self.assertRaises(ValueError):
                inventory(bad)

    def test_exact_osv_coverage_and_alias_dedup(self):
        self.assertEqual(len(osv_fingerprints(osv(), inventory(pins()))), 1)

    def test_missing_clean_dependency_fails(self):
        data = osv()
        data["results"][1]["packages"].pop()
        with self.assertRaises(ValueError):
            osv_fingerprints(data, inventory(pins()))

    def test_duplicate_source_fails(self):
        data = osv()
        data["results"].append(data["results"][0])
        with self.assertRaises(ValueError):
            osv_fingerprints(data, inventory(pins()))

    def test_static_scope_and_redaction(self):
        paths = {"main.py", ".github/workflows/test.yml"}
        report = {"results": [
            {"check_id": "sentinel-vendor-rules.python.lang.security.example",
             "path": "main.py", "start": {"line": 1, "col": 1}, "extra": {"lines": "PRIVATE-MATCH"}},
            {"check_id": "sentinel-vendor-rules.yaml.github-actions.security.example",
             "path": ".github/workflows/test.yml", "start": {"line": 2, "col": 1}}],
            "paths": {"scanned": list(paths)}, "errors": [], "skipped_rules": [], "engine_requested": "OSS"}
        rows = semgrep_fingerprints(report, paths)
        self.assertEqual({name for name, _ in rows}, {"python", "workflows"})
        self.assertNotIn("PRIVATE-MATCH", json.dumps(sorted(rows)))
        with self.assertRaises(ValueError):
            semgrep_fingerprints(report, paths | {"another.py"})

    def test_distinct_secret_paths_not_collapsed(self):
        findings = [{"File": "app/" + char * 30 + "/secrets.txt", "RuleID": "generic-api-key",
                     "Commit": "c" * 40, "StartLine": 1, "StartColumn": 1,
                     "EndLine": 1, "EndColumn": 10, "Secret": "PRIVATE-MATCH"} for char in ("a", "b")]
        digests = secret_fingerprints(findings)
        self.assertEqual(len(digests), 2)
        result = public_summary({"dependencies": set(), "python": set(), "workflows": set(), "secrets": digests}, {}, [])
        exposed = json.dumps(result)
        for prohibited in ("PRIVATE-MATCH", "secrets.txt", "generic-api-key", "c" * 40, *digests):
            self.assertNotIn(prohibited, exposed)
        self.assertNotIn("finding_count", result)

    def test_scanner_error_not_clean(self):
        result = public_summary({"dependencies": set(), "python": set(), "workflows": set(), "secrets": set()}, {}, ["secrets"])
        self.assertEqual(result["status"], "scanner_error")
        self.assertNotIn("secrets", result["finding_set_digests"])


if __name__ == "__main__":
    unittest.main()
