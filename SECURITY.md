# Reporting security and verdict issues

Report vulnerabilities and potential false passes privately. Examples include reading unauthorized evidence, accepting a mismatched configuration, or returning PASS when mandatory evidence is missing or a release rule was violated.

## Contact the maintainers

Visit [GitHub Security Advisories](https://github.com/yestto/amr-stop-gate/security/advisories). If GitHub shows **Report a vulnerability**, use that private form. Otherwise open a public issue titled `Private security contact requested` with a brief request to arrange a private channel. Keep the details, raw recordings and reproduction inputs out of the public issue. [GitHub private reporting guide](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately)

In a private report, include the version or commit, the affected check or component, the expected and observed result, and a minimal reproduction when available. For a verdict issue, identify the policy and the timing, clearance, identity or coverage evidence in question. Redact sensitive data and attach only recordings you are authorized to share.

## Scope and handling

Triage focuses on the newest alpha release and the current main branch. If a problem was found on an older revision, include it and whether the current version reproduces it. Maintainers review impact and coordinate disclosure with the reporter.

Use authorized lab or simulator inputs when reproducing an issue. For an active robot incident, follow the site's safety and incident procedures. The browser workspace binds to localhost for local review. Review bundles copy input MCAP and include configuration and derived measurements. Check artifact access and retention before sharing or uploading a bundle to CI. [Capture contract](docs/capture-contract.md) · [Support](SUPPORT.md)
