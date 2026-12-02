# Contributing

Open an issue describing the robot setup, simulator or recording source, expected verdict, and actual verdict. Include the AMR Stop Gate version, Python version, and the smallest policy and capture that reproduce it. Attach only recordings you can share publicly. For a vulnerability or a potential false pass, see [SECURITY.md](SECURITY.md).

## Run the project locally

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[release]'
python -m unittest discover -s tests -v
python -m build
python -m twine check --strict dist/*
```

Changes to measurements or verdicts should include a regression test with a clear expected outcome. Changes to the machine-readable result or policy should update the [capture and review contract](docs/capture-contract.md) and describe the compatibility impact in the [changelog](CHANGELOG.md).

If contributing a fixture, include its origin, the relevant topic names, the expected verdict, the measurements that establish it, and any license notices. Use simulated or de-identified recordings when possible. Contributions are accepted under the project's [Apache 2.0 license](LICENSE).
