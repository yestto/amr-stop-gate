# Preparing a release

## Check the candidate

- Review the unreleased changelog and record changes to inputs, outputs and evidence compatibility.
- Run the unit suite on the exact revision. For browser changes, build the workspace with the lockfile and run its integration tests with the workspace dependencies.
- Rebuild the source archive and wheel from a clean checkout, then run `python -m twine check --strict dist/*`.
- Install the wheel in a fresh environment. Rebuild and verify the recorded demo from the source archive. Compare the resulting verdicts and manifests with the checked-in references.
- Inspect the relevant CI jobs and evidence. A successful replay of an expected BLOCK is a successful reproduction of a failed safety policy, with the BLOCK retained in the report.

The distribution and demo checks run in the [verification workflow](../.github/workflows/check.yml). The [navigation workflow](../.github/workflows/navigation.yml) separately evaluates Gazebo missions and can block on a demonstrated issue or hold on incomplete evidence.

## Publish with release notes

Record the source revision, package version, how to reproduce the examples, known limitations and any changes needed by downstream users. Publish artifacts from the tested revision. Preserve prior tags, packages and evidence so earlier reviews stay reproducible. Describe simulator results and physical validation as separate outcomes. [Changelog](../CHANGELOG.md) · [Architecture](architecture.md)
