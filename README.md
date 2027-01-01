# Cerebrum Builds

This is where the CerebrumDev.ai Factory saves the software it builds, one branch for each build.
`main` holds only the check that can judge a build (the "Store acceptance gate") and some upkeep jobs. No product code is on `main`.

This repository is public. Anything on a build branch can be read by anyone.

## Status

**In use as storage. The acceptance gate has never run here, so no build in this repository is certified.** Checked on 1 January 2027 at commit `b66d366`.

| | |
|---|---|
| Last change to `main` | 29 October 2026, a README correction |
| Last build saved | 1 January 2027, at the time of this check |
| Build branches | About a hundred. Only a few hold a finished product; most are early or stopped builds from November 2026. |
| Store acceptance gate | Never run in this repository. No build branch carries its `store-gate` result. |
| Tests of the gate's own scripts | They run on pull requests only. Last run 28 October 2026: passed. |
| Branch hygiene (nightly) | Has never passed. Its time limit stops it. See below. |
| Image mirror (weekly) | Has never passed. See below. |
| Deployment | None. A build here is source code, not a running service. |

## What is on a build branch

A branch is named `build/plt_<id>`. The subject of its newest commit says how far the build got:

| Newest commit says | What the branch holds |
|---|---|
| `<name>: passed all its steps` | A finished product by the Factory's own steps: `app/`, `tests/`, `vendor/`, `Dockerfile`, `README.md` |
| `<name>: not finished: ...` | A product whose build was held or had not ended |
| `factory: hand off to store-gate` | A full product from November 2026 that was waiting for the gate |
| `factory: FAILED ...` or `STOPPED ..., not certified` | A build that failed or was stopped, some with a partial product |
| `factory: CLONER passed`, `seed ...` and other step names | Nearly all hold only the blocks and plans a build starts from, with no application. Most branches are of this kind. |

"Passed all its steps" is the Factory's own verdict. It is not a result of the gate below. Some build branches also carry their own `ci` workflow that runs the product's tests on every push, and those runs failed on at least one build that says "passed all its steps". Others, the three newest finished builds at this check among them, have no such workflow, so GitHub does not run their tests. Look at this before you rely on a build.

To see the state of every branch:

```bash
git clone --bare --depth 1 --no-single-branch https://github.com/bopoadz-del/cerebrum-builds-pub
git -C cerebrum-builds-pub.git for-each-ref --sort=-committerdate \
  --format='%(committerdate:short) %(refname:short) %(contents:subject)' refs/heads
```

To run a build, check out its branch and follow the `README.md` there.

A tag `archive/<id>/<date>` keeps an earlier state of a build. The ones there at this check are from 20 and 21 November 2026.

## The Store acceptance gate

`.github/workflows/store-gate.yml`. It is started by hand or through GitHub's API, never by a push, and it needs one input, `build_ref`: the `build/plt_*` branch to judge. It then:

1. takes the branch's code, and the gate's helper scripts from `main`;
2. starts Postgres and builds the branch's `Dockerfile`;
3. starts the product on Postgres and reads `/health`;
4. scans the code with `bandit` and the requirements with `pip-audit`;
5. runs the branch's own `scripts/acceptance.py` against the running product;
6. counts the checks that passed, k out of N, and passes only when k equals N;
7. writes the result on the branch's commit as the `store-gate` status.

An image that cannot be pulled is recorded as an error of the gate, not as a failure of the product.

What stands in the way today:

- The builds saved from 25 December 2026 to 1 January 2027 have no `scripts/acceptance.py`, so the gate could not score them.
- The gate's own scripts are tested; the whole gate has not been proven in this repository.

`.github/store_gate/revoked_certifications.json` lists two gate results that were withdrawn in October 2026. They belong to runs in an earlier repository, and their branch is not here. `revoke-certifications.yml` applies that list when it changes.

## The upkeep jobs, and why they fail

**Branch hygiene** (`branch-hygiene.yml`, nightly). It should tag a build branch that nobody has touched for 90 days as `archive/<id>/<date>` and then delete the branch. Its test step never ends: in `test_a_head_is_never_deleted_when_its_tag_does_not_hold_it` the replaced `tag_sha` always answers with the same wrong commit, and the loop in `archive_tag_for` that looks for a free tag name goes on forever. GitHub stops the job after 10 minutes and the archive step is skipped. So no branch has ever been archived or deleted by it, and there is no `hygiene-ledger` branch. The oldest branch is from 1 November 2026 and turns 90 days old on 30 January 2027.

**Image mirror** (`image-mirror.yml`, Mondays). It should copy the base images the gate and the builds use into the account's own registry on GitHub. In the run of 28 December 2026 none of the four images was copied: the registry refused with `permission_denied`. The gate looks in this mirror first and then tries public registries, so it can still work without it.

## Layout of `main`

| Path | What it holds |
|---|---|
| `.github/workflows/` | `store-gate.yml`, `store-gate-tests.yml`, `branch-hygiene.yml`, `image-mirror.yml`, `revoke-certifications.yml` |
| `.github/store_gate/` | The gate's helper scripts and their tests |
| `.github/hygiene/` | The archive script and its tests |

## Test the scripts

```bash
python -m pip install pytest pyyaml
python -m pytest -q .github/store_gate
python -m pytest -q .github/hygiene --deselect .github/hygiene/test_branch_hygiene.py::test_a_head_is_never_deleted_when_its_tag_does_not_hold_it
```

Without the `--deselect` the second command does not end. Both passed as written when last tried, on 25 December 2026; `main` has not changed since.

## License

MIT, see [LICENSE](LICENSE). Build branches carry code assembled by the Factory from [Cerebrum Blocks](https://github.com/bopoadz-del/Cerebrum-Blocks-pub).
