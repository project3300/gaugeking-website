# Sentinel: Gauge King website

This public-repository pilot adds read-only scanner coverage, not a security
guarantee. It changes no application logic, data/results, Pages assets, Render
configuration, or existing Race Guardian/Skynet workflows.

## Scope

- **Dependency inventory:** OSV-Scanner 2.8.1 in offline mode against the
  public PyPI database, downloaded once per run (100 MB / 90-second caps).
  Both requirements files must contain exact direct pins and all scanner
  package identities must reconcile with the expected inventory.
  There is **no resolved transitive lockfile**, so do not claim transitive
  coverage or say installed environments were scanned. No online fallback
  or project/dependency uploads.
- **Python and workflows:** Semgrep CE 1.190.0, immutable community rule
  revision, language, framework, request, JWT/crypto and GitHub Actions
  security rules. Only root Python files and tracked workflow YAML are
  selected. The exact scanned inventory must match. No app/scraper execution,
  paid Pro engine, inline HTML/JavaScript scan or live traffic. Rule findings
  are potential findings, not confirmed exploits.
- **Secrets:** Gitleaks 8.30.1 checks full checked-out Git history with
  100% redaction. Raw input and output are never published.
- No image, deployed infrastructure, DAST or full authorization-design
  assessment in this stage.

## Public-repository safety

Never publish raw reports, snippets, paths, package/advisory IDs, secret
values, individual finding fingerprints, findings counts, or severity.
The one-day public artifact contains only scanner completion/error status,
coverage counts and a single opaque finding-set digest per successful layer.
Raw output lives in an ephemeral directory and is not printed; scanner
failures fail visibly. A changed digest warrants private triage. A clean
workflow conclusion means scans completed, not that no findings exist.
No automated issue writes, Copilot dispatch, automatic fixes, merge or deploy.

## Cost and approval

One Linux job capped at 15 minutes; one daily scan at 18:53 UTC (04:53
Brisbane), same-repository main PRs, and optional manual dispatch. Fork PRs
are not executed. Superseded PR checks cancel. No retry loop, app dependency
installation, private service probes, saved scanner cache or paid scanner
subscription. Existing CI stays unchanged. This Sentinel PR needs Mark's
explicit approval after successful validation. A main-branch merge may trigger
the existing website results/Pages and Render deployment pipelines.
