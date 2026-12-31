"""Bounded offline/local scanners; no public detailed findings."""
import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path
from sentinel_security.core import (REQUIREMENTS, RULES, inventory, osv_fingerprints,
    semgrep_fingerprints, secret_fingerprints, public_summary)


def targets():
    r = subprocess.run(["git", "ls-files", "-z"], stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL, check=True, timeout=15)
    paths = []
    for raw in r.stdout.decode("utf-8").split("\0"):
        if not raw:
            continue
        p = Path(raw)
        selected = ((len(p.parts) == 1 and p.suffix == ".py")
                    or (raw.startswith(".github/workflows/") and p.suffix in (".yml", ".yaml")))
        if selected:
            if p.is_symlink() or not p.is_file() or p.is_absolute() or ".." in p.parts:
                raise ValueError("unsafe scan target")
            paths.append(p.as_posix())
    if not paths or len(paths) > 300:
        raise ValueError("missing or over-budget source targets")
    return sorted(set(paths))


def run(command, work, name, seconds, report=None, env=None):
    out, err = work / (name + ".out"), work / (name + ".err")
    with out.open("w", encoding="utf-8") as stdout, err.open("w", encoding="utf-8") as stderr:
        result = subprocess.run(command, stdout=stdout, stderr=stderr, timeout=seconds,
                                check=False, env=env)
    path = report or out
    if not path.is_file() or path.stat().st_size > 30_000_000 or err.stat().st_size > 2_000_000:
        raise ValueError("missing or oversized report")
    return json.loads(path.read_text(encoding="utf-8")), result.returncode


def download_pypi(work):
    cache = work / "osv-db"
    archive = cache / "osv-scalibr" / "PyPI" / "all.zip"
    archive.parent.mkdir(parents=True)
    subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location",
                    "--proto", "=https", "--proto-redir", "=https", "--max-time", "90",
                    "--max-filesize", "100000000",
                    "https://osv-vulnerabilities.storage.googleapis.com/PyPI/all.zip",
                    "--output", str(archive)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   timeout=95, check=True)
    size = archive.stat().st_size
    with archive.open("rb") as f:
        if not 0 < size <= 100_000_000 or f.read(4) != b"PK\x03\x04":
            raise ValueError("invalid public advisory archive")
    return cache


def scan(args):
    coverage = {"dependency_files": 0, "direct_package_versions": 0, "dependencies_verified": False,
                "python_files": 0, "workflow_files": 0, "static_coverage_verified": False,
                "git_history_scan_completed": False}
    found = {name: set() for name in ("dependencies", "python", "workflows", "secrets")}
    errors = []
    with tempfile.TemporaryDirectory(prefix="sentinel-") as temp:
        work = Path(temp)
        empty = work / "empty.toml"
        empty.touch()
        try:
            expected = inventory({f: Path(f).read_text(encoding="utf-8") for f in REQUIREMENTS})
            coverage["dependency_files"] = len(expected)
            coverage["direct_package_versions"] = len(set.union(*expected.values()))
            cache = download_pypi(work)
            env = dict(os.environ, OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY=str(cache))
            command = [args.osv, "scan", "source", "--offline", "--all-packages", "--no-ignore",
                       "--config=" + str(empty), "--format=json"]
            command.extend("--lockfile=" + f for f in REQUIREMENTS)
            report, code = run(command, work, "osv", 100, env=env)
            rows = osv_fingerprints(report, expected)
            if code not in (0, 1) or (code == 1) != bool(rows):
                raise ValueError("dependency scanner status mismatch")
            found["dependencies"] = rows
            coverage["dependencies_verified"] = True
        except (OSError, ValueError, TypeError, subprocess.SubprocessError):
            errors.append("dependencies")

        try:
            selected = targets()
            py = [p for p in selected if p.endswith(".py")]
            workflows = [p for p in selected if p.startswith(".github/workflows/")]
            if not py or not workflows:
                raise ValueError("missing required target group")
            command = ["semgrep", "scan", "--oss-only", "--metrics=off", "--disable-version-check",
                       "--disable-nosem", "--no-git-ignore", "--strict", "--json", "--quiet", "--jobs", "2"]
            for rule in RULES:
                command.extend(["--config", "sentinel-vendor-rules/" + rule])
            report, code = run(command + selected, work, "semgrep", 160)
            if code != 0:
                raise ValueError("static scanner failure")
            for name, digest in semgrep_fingerprints(report, set(selected)):
                found[name].add(digest)
            coverage.update(python_files=len(py), workflow_files=len(workflows), static_coverage_verified=True)
        except (OSError, ValueError, TypeError, subprocess.SubprocessError):
            errors.extend(["python", "workflows"])

        try:
            raw = work / "gitleaks.json"
            report, code = run([args.gitleaks, "git", "--config", args.gitleaks_config,
                "--gitleaks-ignore-path", args.ignore_path, "--ignore-gitleaks-allow",
                "--log-opts=--all", "--report-format", "json", "--report-path", str(raw),
                "--redact=100", "--exit-code", "1", "--no-banner", "--timeout", "240", "."],
                work, "gitleaks", 260, report=raw)
            rows = secret_fingerprints(report)
            if code not in (0, 1) or (code == 1) != bool(rows):
                raise ValueError("secret scanner status mismatch")
            found["secrets"] = rows
            coverage["git_history_scan_completed"] = True
        except (OSError, ValueError, TypeError, subprocess.SubprocessError):
            errors.append("secrets")

    result = public_summary(found, coverage, errors)
    Path(args.output).write_text(json.dumps(result, separators=(",", ":")) + "\n", encoding="utf-8")
    print("Sentinel scanner error; see aggregate coverage metadata." if errors else "Sentinel report-only scans completed.")
    return 1 if errors else 0


def main():
    parser = argparse.ArgumentParser()
    for arg in ("osv", "gitleaks", "gitleaks-config", "ignore-path", "output"):
        parser.add_argument("--" + arg, required=True)
    return scan(parser.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
