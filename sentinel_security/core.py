"""Validation and opaque public-repository security reporting."""
import hashlib
import json
import re
from pathlib import PurePosixPath

REQUIREMENTS = ("requirements.txt", "race_control_requirements.txt")
RULES = (
    "python/lang/security",
    "python/fastapi/security",
    "python/requests/security",
    "python/cryptography/security",
    "python/jwt/security",
    "yaml/github-actions/security",
)
_PREFIXES = tuple("sentinel-vendor-rules." + rule.replace("/", ".") + "." for rule in RULES)
_ADVISORY = re.compile(r"^(?:CVE-\d{4}-\d{4,}|GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}|[A-Z][A-Z0-9-]{1,24}-\d{4}-\d+)$")
_PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]*)(?:\[[A-Za-z0-9_,.-]+\])?==([0-9][A-Za-z0-9.!+_-]{0,79})$")


def canonical_name(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def inventory(texts):
    if set(texts) != set(REQUIREMENTS):
        raise ValueError("wrong requirements scope")
    result = {}
    for filename, text in texts.items():
        pins = set()
        names = set()
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            match = _PIN.fullmatch(line)
            if not match:
                raise ValueError("non-exact or unsupported requirement")
            name = canonical_name(match.group(1))
            if name in names:
                raise ValueError("duplicate direct dependency")
            names.add(name)
            pins.add((name, match.group(2)))
        if not pins:
            raise ValueError("empty requirement file")
        result[filename] = pins
    if len(set.union(*result.values())) > 500:
        raise ValueError("over-budget dependency inventory")
    return result


def fingerprint(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


def osv_fingerprints(report, expected):
    if not isinstance(report, dict) or not isinstance(report.get("results"), list):
        raise ValueError("invalid OSV report")
    seen_sources = set()
    findings = set()
    for source in report["results"]:
        if not isinstance(source, dict) or not isinstance(source.get("source"), dict) or not isinstance(source.get("packages"), list):
            raise ValueError("invalid OSV source")
        source_info = source["source"]
        filename = PurePosixPath(str(source_info.get("path"))).name
        if filename not in expected or filename in seen_sources or source_info.get("type") != "lockfile":
            raise ValueError("unexpected OSV source")
        seen_sources.add(filename)
        seen = set()
        for entry in source["packages"]:
            if not isinstance(entry, dict) or not isinstance(entry.get("package"), dict):
                raise ValueError("invalid OSV entry")
            pkg = entry["package"]
            if not isinstance(pkg.get("name"), str) or not isinstance(pkg.get("version"), str) or pkg.get("ecosystem") != "PyPI":
                raise ValueError("invalid OSV package")
            ident = (canonical_name(pkg["name"]), pkg["version"])
            if ident not in expected[filename] or ident in seen:
                raise ValueError("unexpected package identity")
            seen.add(ident)
            vulnerabilities = entry.get("vulnerabilities", [])
            groups = entry.get("groups", [])
            if not isinstance(vulnerabilities, list) or not isinstance(groups, list):
                raise ValueError("invalid advisory list")
            ids = set()
            for v in vulnerabilities:
                if not isinstance(v, dict) or not _ADVISORY.fullmatch(str(v.get("id", ""))):
                    raise ValueError("invalid advisory identifier")
                ids.add(v["id"])
            remaining = set(ids)
            for group in groups:
                if not isinstance(group, dict) or not isinstance(group.get("ids"), list) or not isinstance(group.get("aliases"), list):
                    raise ValueError("invalid alias group")
                members, aliases = group["ids"], group["aliases"]
                if not members or any(not isinstance(v, str) or v not in ids for v in members) or any(not isinstance(v, str) or not _ADVISORY.fullmatch(v) for v in aliases):
                    raise ValueError("invalid advisory group")
                remaining.difference_update(members)
                cves = sorted({v for v in members + aliases if v.startswith("CVE-")})
                canonical = cves if len(cves) == 1 else sorted(set(members))
                for advisory in canonical:
                    findings.add(fingerprint("osv", *ident, advisory))
            for advisory in remaining:
                findings.add(fingerprint("osv", *ident, advisory))
        if seen != expected[filename]:
            raise ValueError("incomplete package inventory")
    if seen_sources != set(expected):
        raise ValueError("incomplete requirement-file coverage")
    return findings


def semgrep_fingerprints(report, targets):
    if (not isinstance(report, dict) or not isinstance(report.get("results"), list)
            or report.get("errors") != [] or report.get("skipped_rules") != []
            or report.get("engine_requested") != "OSS"):
        raise ValueError("incomplete Semgrep report")
    paths = report.get("paths")
    if not isinstance(paths, dict) or not isinstance(paths.get("scanned"), list):
        raise ValueError("missing scanned path inventory")
    if {PurePosixPath(p).as_posix() for p in paths["scanned"] if isinstance(p, str)} != set(targets):
        raise ValueError("incomplete source coverage")
    findings = set()
    for item in report["results"]:
        if not isinstance(item, dict) or not isinstance(item.get("start"), dict):
            raise ValueError("invalid static finding")
        rule, path = item.get("check_id"), item.get("path")
        loc = item["start"]
        if (not isinstance(rule, str) or not rule.startswith(_PREFIXES)
                or not isinstance(path, str) or path not in targets
                or type(loc.get("line")) is not int or type(loc.get("col")) is not int):
            raise ValueError("unrecognized Semgrep metadata")
        scanner = "workflows" if path.startswith(".github/workflows/") else "python"
        findings.add((scanner, fingerprint("semgrep", rule, path, loc["line"], loc["col"])))
    return findings


def secret_fingerprints(report):
    if not isinstance(report, list):
        raise ValueError("invalid secret report")
    fingerprints = set()
    for row in report:
        if not isinstance(row, dict):
            raise ValueError("invalid secret finding")
        filename, rule, commit = row.get("File"), row.get("RuleID"), row.get("Commit")
        if not isinstance(filename, str) or not filename or not isinstance(rule, str) or not rule or not isinstance(commit, str) or not re.fullmatch(r"[a-fA-F0-9]{40}|[a-fA-F0-9]{64}", commit):
            raise ValueError("invalid secret finding identity")
        coordinates = []
        for key in ("StartLine", "StartColumn", "EndLine", "EndColumn"):
            value = row.get(key)
            coordinates.append(value if type(value) is int and value > 0 else 0)
        # Preserve precise identities even when path display would collide, but
        # never publish paths, rule IDs, commit IDs or secret content.
        fingerprints.add(fingerprint("gitleaks", filename, rule, commit.lower(), *coordinates))
    return fingerprints


def public_summary(fingerprints, coverage, errors):
    """Only completion, coverage and one-way set digests are public."""
    names = {"dependencies", "python", "workflows", "secrets"}
    safe_errors = sorted(set(errors) & names)
    if set(errors) - names:
        raise ValueError("unexpected scanner identifier")
    return {
        "status": "scanner_error" if safe_errors else "complete",
        "scanner_errors": safe_errors,
        "coverage": coverage,
        "fingerprint_schema": 1,
        "finding_set_digests": {
            name: hashlib.sha256(("\n".join(sorted(fingerprints[name])) + "\n").encode()).hexdigest()
            for name in sorted(names) if name not in safe_errors
        },
        "limitations": ["direct-pypi-pins-only", "no-transitive-lockfile",
                        "no-inline-html-js", "no-live-probes", "no-runtime-image",
                        "no-deployed-render-configuration-audit"],
    }
