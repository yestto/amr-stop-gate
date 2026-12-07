# Contributing

Start with the [project vision](VISION.md) and [architecture](docs/architecture.md). Use [GitHub Issues](https://github.com/yestto/amr-stop-gate/issues) to report an ordinary bug or discuss a proposed change. Include the smallest case that reproduces the behavior. Report a potential false pass or vulnerability privately. [Security policy](SECURITY.md)

## Set up the checkout

Use Python 3.11 or later on macOS or Linux. Install the optional workspace dependencies if you are changing the browser review or its API.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[release]'
python -m unittest discover -s tests -v
```

For workspace changes, use the Node version supported by `web/package.json` and install the same test client dependency used in CI.

```bash
python -m pip install -e '.[workspace]' httpx2
npm --prefix web ci
npm --prefix web run build
python -m unittest discover -s tests -p 'test_workspace.py' -v
```

## Reproduce a finding

A recorded demo runs without Docker. Use a fresh output directory.

```bash
python examples/stop-source/build.py --out reviews/contributor-demo
amr-stop-gate verify reviews/contributor-demo/intervention/stopping-review
```

The verifier should report `Verified · BLOCK`. This example demonstrates a protective override that violated the required stop-source policy. To record a fresh simulated mission pair, follow the Docker and ROS 2 instructions in the [navigation benchmark](examples/navigation/README.md).

## Prepare a pull request

- Describe the problem, the relevant issue, and the command and results that verify your change.
- Add or update a regression test when a measurement, evidence rule or verdict changes. State the expected outcome for missing or inconsistent evidence.
- Update the [capture contract](docs/capture-contract.md) or [navigation telemetry contract](docs/architecture.md#navigation-telemetry-contract) when an input, output or interpretation changes. Record compatibility changes in the [changelog](CHANGELOG.md).
- Include the origin, relevant topics, expected verdict, and any third-party notices for a contributed fixture. Confirm that you have permission to share its contents. Keep customer captures and generated reviews local unless the data owner authorizes publication.

Maintainers review the implementation, evidence and documentation before merging. Follow the [code of conduct](CODE_OF_CONDUCT.md). Contributions are accepted under the project’s [Apache-2.0 license](LICENSE). [Release preparation](docs/releasing.md)
