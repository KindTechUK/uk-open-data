# Contribute

There are four ways to add to Kindtech, and two of them are in this package.
Each one is a small, whole piece of work with a guide, a template and a
checklist.

| Way in | Where | Who it suits | What you add |
| --- | --- | --- | --- |
| [Add a data source](add-a-data-source.md) | this package | Analysts and data volunteers | One loader that reads a public dataset and says where it came from |
| [Add an analysis](add-an-analysis.md) | this package | Analysts with a real charity question | One question, the columns it needs, its method, a map and the checks a person must make |
| [Add a skill](https://github.com/KindTechUK/plugins/blob/main/CONTRIBUTING.md) | [plugins](https://github.com/KindTechUK/plugins) | Charity digital leads and people who write prompts | One skill for an AI assistant, with tests that show it helps |
| [Add a use case](https://github.com/KindTechUK/awesome-charity-ai-use-cases) | [the use cases list](https://github.com/KindTechUK/awesome-charity-ai-use-cases) | Charity staff, with no code | One worked example of AI used in a charity |

A fix to the docs or to a bug is welcome too. You do not need to ask first.

## Before you start

- **Open an issue first for anything new.** Say what you want to add and why.
  We will tell you early whether it fits, so you do not build something we
  cannot merge.
- **Set up the project** with the steps in
  [DEVELOPERS.md](https://github.com/KindTechUK/uk-open-data/blob/main/DEVELOPERS.md).
  You need [uv](https://docs.astral.sh/uv/).
- **Read the shared rules.** The
  [contributing guide](https://github.com/KindTechUK/.github/blob/main/CONTRIBUTING.md)
  covers how to sign off your commits, and the
  [AI policy](https://github.com/KindTechUK/.github/blob/main/AI_POLICY.md)
  covers work done with an AI tool. Both apply here.

Small, well described issues carry the
[`good first issue`](https://github.com/KindTechUK/uk-open-data/labels/good%20first%20issue)
label.

## Three rules that apply to every change

1. **No data about real people.** Never put a real person's name, address,
   full postcode or case details in code, tests, docs, issues or pull
   requests. Use invented people.
2. **Tests do not use the network.** Save a few rows in the test and stand in
   for the web request, as the existing tests do.
3. **Public data keeps its licence.** Say who publishes the data, under which
   licence, and how to credit it.

## The checks

Run these before you open a pull request. CI runs the same ones.

```bash
uv run --group dev ruff check .
uv run --group dev ruff format --check .
uv run --with "ast-grep-cli==0.51.3" ast-grep scan --config .ast-grep/sgconfig.yml src/
uv run --group dev ty check src
uv run --group dev pytest
uv run --group dev mkdocs build --strict
```
