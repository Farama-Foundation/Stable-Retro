# Stable-retro docs

This folder contains the documentation for [StableRetro](https://github.com/Farama-Foundation/stable-retro).

If you are modifying an atari environment page, please follow the instructions below. For more information about how to contribute to the documentation go to our [CONTRIBUTING.md](https://github.com/Farama-Foundation/Celshast/blob/main/CONTRIBUTING.md)

## Instructions for modifying environment pages

TODO - Add details

## Build the Documentation

Install the required packages and StableRetro (or your fork):

```
pip install stableretro
pip install -r docs/requirements.txt
```

To build the documentation once:

```
cd docs
make dirhtml
```

To rebuild the documentation automatically every time a change is made:

```
cd docs
sphinx-autobuild -b dirhtml . _build
```

## Agent and LLM support

The website is also published for LLMs and agents: `docs/_extra/llms.txt` (an index of the documentation, update it when adding or renaming pages) and `docs/_extra/robots.txt` are copied to the site root, `sphinx-sitemap` generates `sitemap.xml`, and the docs workflows build a markdown copy of every page (e.g., `getting_started/` → `getting_started.md`) with:

```
sphinx-build -b markdown -d _build/.doctrees docs _build_md
rsync -a --include='*/' --include='*.md' --exclude='*' --prune-empty-dirs _build_md/ _build/
```
