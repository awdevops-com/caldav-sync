## What this changes

<!-- A short description, and the reason for it. Link the related issue if there is one. -->

Closes #

## How I tested it

<!-- Commands you ran and what you saw. -->

## Checklist

- [ ] I ran `docker compose run --rm unit-tests` (or `python3 -m unittest discover -s tests/unit`).
- [ ] I ran `tests/integration/run.sh`, or I explain below why it doesn't apply.
- [ ] I added or updated tests for the behaviour change.
- [ ] If I added a script, setting or command, I updated the README, `config/example.*.yaml` and `tests/unit/test_project_config.py`.
- [ ] This doesn't weaken the guards on deletes, backups or credentials, or I explain why it's needed.
- [ ] No credentials, real calendar IDs or monitoring URLs are in this change.
