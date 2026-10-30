# What's left — your checklist

Everything here needs your identity (GitHub/PyPI account) or a browser, which is
why it is yours and not done already. Ordered by impact.

Current state: 346 tests passing, 98% coverage, ruff clean, Docker image builds
and serves, package builds and passes `twine check`, 10 commits, clean tree.

---

## 1. Push to GitHub — the only hard blocker (5 min)

Nothing else matters until this exists.

```bash
gh auth login                 # if you have not already
cd ~/Desktop/Project/agent-eval-master
gh repo create agent-eval --public --source=. --push
```

No `gh`? Create the repo in the browser, then:

```bash
git remote add origin https://github.com/YOUR_USERNAME/agent-eval.git
git branch -M main
git push -u origin main
```

Check afterwards: the Actions tab should show `tests` and `agent-eval-gate`
running. The test matrix covers Python 3.10-3.13, which has never been executed
locally — this is the first real proof it works on 3.10.

## 2. Fix the placeholder badge URLs (2 min)

`README.md` and `README.zh-CN.md` both contain `OWNER`. A broken badge on a
public repo reads as abandoned.

```bash
sed -i 's|github.com/OWNER/agent-eval|github.com/YOUR_USERNAME/agent-eval|g' \
    README.md README.zh-CN.md docs/PUBLISHING.md
git commit -am "docs: point badges and install URL at the real repo" && git push
```

## 3. Add a screenshot of /compare (10 min)

**Highest impression-per-minute item left.** The red GATE WOULD BLOCK banner
communicates the whole project before anyone reads a word.

```bash
AGENT_EVAL_DB=eval.db ./.venv/bin/uvicorn agent_eval.web:app --port 8000
```

Open <http://127.0.0.1:8000/compare?a=baseline&b=candidate>, screenshot it, save
as `docs/screenshot-gate.png`, and put it directly under the README title:

```markdown
![The gate blocking a regression](docs/screenshot-gate.png)
```

While you are there: **look at every page** and tell me what is visually off.
The design was written without a browser available, so it is unverified by eye.

## 4. Publish to PyPI (20 min, optional)

Makes `pip install agent-eval-gate` work for strangers. The release workflow and
packaging are done; this is account setup.

1. Create an account at <https://pypi.org/account/register/>
2. Configure Trusted Publishing at
   <https://pypi.org/manage/account/publishing/> —
   project `agent-eval-gate`, owner `YOUR_USERNAME`, repo `agent-eval`,
   workflow `release.yml`, environment `pypi`
3. Tag and push:

```bash
git tag v0.2.0 && git push origin v0.2.0
```

The workflow builds, verifies the tag matches the packaged version, and
publishes. Rehearse against TestPyPI first if you want (see
`docs/PUBLISHING.md`).

**Irreversible:** a published version number can be yanked but never reused.

Note: the distribution is `agent-eval-gate` because `agent-eval` is taken on
PyPI by an unrelated project. The command users type is still `agent-eval`.

## 5. Deploy the live demo (15 min, optional)

Turns the repo from "code I can read" into "thing I can click".

```bash
fly launch --no-deploy      # accept the detected Dockerfile
fly deploy
fly open
```

Then add the URL to the top of both READMEs. Railway and Render work the same
way. Avoid Vercel/Netlify — this is a long-running process, not serverless.

## 6. Before putting it on a CV

Make sure you can answer these three in your own words. They *are* the project,
and any decent interviewer will ask:

- **Why McNemar's test and not a t-test?** (paired binary outcomes per case, not
  continuous means)
- **Why the exact test and not chi-square?** (eval suites are small; the
  approximation is invalid at low counts)
- **Why is the bootstrap CI not a second gate?** (two chances to declare
  significance pushes the real false-block rate above the stated alpha)

The reasoning is written out in `docs/IMPROVEMENTS.md` and the commit messages.

## 7. Grow the suite before trusting it on real work

At alpha=0.05 McNemar needs 6 one-directional flips, so a suite under 6 cases
can never block. `examples/cases.yaml` has 8; a real suite wants 15-30. Pull
them from actual failures your agent has had — every incident becomes a case.

---

## Deliberately not on this list

- Renaming the import package — `agent_eval` is fine, only the PyPI
  distribution name needed changing
- Postgres, an ORM, async rewrite, mypy --strict — reasons in
  `docs/IMPROVEMENTS.md`
- "Run my agent in the browser" — `command_exit` executes shell commands by
  design, so accepting user-submitted cases on a public host is remote code
  execution. Needs real per-run sandboxing, not a timeout
