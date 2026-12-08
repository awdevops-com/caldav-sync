# Contributing to caldav-sync

Thanks for your interest in improving caldav-sync. Please read the
[Code of Conduct](CODE_OF_CONDUCT.md) first.

## Before you start

- **Bugs and small fixes:** open an issue, or go straight to a pull request.
- **New features or behaviour changes:** open an issue first so we can agree
  the approach before you spend time on it.
- **Security problems:** don't open a public issue. Follow [SECURITY.md](SECURITY.md).

## Development setup

You need Docker. Python 3.9+ with PyYAML is enough to run the unit tests
without Docker.

```sh
git clone https://github.com/awdevopscom/caldav-sync
cd caldav-sync
docker compose run --rm unit-tests
tests/integration/run.sh
```

Or run the unit tests on the host:

```sh
python3 -m unittest discover -s tests/unit -v
```

## Ground rules

- **Run both suites** after any change. CI runs them on every pull request.
- **Add a test** for every behaviour change. For a guard, check that the test
  fails when the guard is removed.
- **Keep the user's data safe.** Deletes propagate both ways, so do not weaken
  the guards in `clear-calendar`, `backup` or the sync loop without a clear
  reason and an issue to discuss it.
- **Never commit credentials or real calendar data.** `config/config.yaml` and
  `config/credentials.yaml` are gitignored. Tests must not read them.
- **Use placeholders in examples.** Update `config/example.*.yaml` whenever a
  setting is added or renamed.
- **Keep the README in step.** When you add a script, setting or command, update
  the README and `tests/unit/test_project_config.py` together.
- **Pin dependencies.** Add new packages to `requirements.in` and regenerate
  `requirements.txt` with hashes, as described in the README. Don't add an
  unpinned dependency.
- **Stay within the supported Python.** Host tests run on Python 3.9, so avoid
  newer syntax in `tests/unit`.

## Pull requests

1. Fork the repository and create a branch from `main`.
2. Make your change, with tests and documentation updates.
3. Run both test suites.
4. Open a pull request and fill in the template. Describe what changed and why,
   and how you tested it.

Keep pull requests focused. One fix or feature per pull request is easier to
review.

## Commit messages

Use a short imperative summary (for example, "Retry backup when the disk is
full"), with more detail in the body if the reason isn't obvious.

## Licence

By contributing, you agree that your contribution is licensed under the
project's [BSD 3-Clause Licence](LICENSE).
