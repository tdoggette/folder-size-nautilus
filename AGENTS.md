# folder-size-nautilus

If you work on show-folder-size-nautilus, start at "If you come from" in `benchmark/README.md`.

A Nautilus extension that adds one column, Total Size. `README.md` says what it does and its
limits. Its "Development" section says why the code is as it is: read that before changing
`folder_size.py`.

## What the owner has decided

- The aim is a highly polished project whose last version never needs another: whoever has it
  never has to think about it again. That version isn't expected soon. The owner is the user for
  now; having no other users is no reason to do less.
- So, when weighing what a review finds: a size that looks exact but isn't comes first, and so does a
  document that says something else than the code does. Whatever depends on how Nautilus works
  inside must fail towards measuring less or showing Nautilus's own text, never towards a wrong
  size or a busy disk. A way to deliver updates, and more speed, matter little.
- It does one thing. Only Nautilus, 43 and later. In order: correct, simple, fast, light.
- One installed file, one command to install, one to remove, and nothing left behind. No
  packages, no scan at login, and no more than 4,096 saved sizes.
- Typical use is folders holding many small folders.
- On a hard drive, sparing the drive comes before everything else, speed included. SSDs must not
  get slower for it. File systems that can't be measured gently there are dropped.
- A disk isn't touched while no window shows the column.
- Whoever looks after a network must never notice that somebody has this installed. Nothing that can
  be on a server is measured or asked anything.
- show-folder-size-nautilus is a friendly rival. The comparison must be one that its author
  would call fair: losses shown, everything repeatable, at most 30 rows, chosen by the rule
  in `benchmark/README.md`. Never tune the code to the benchmark.
- The README compares every folder size extension we know of, in its current release, so that a person sees what
  sets each apart. The full tables are in `COMPARISON.md`.
- After 1.4 there are only fixes, until that project releases a new version. A size that
  stays wrong, or a freeze, is always worth one.
- Ask before pushing. Work goes straight to `main`, without pull requests.

## Changing it

- `COLUMN`, `ATTRIBUTE` and the class name must not change: people's settings refer to them.
- `make check` before every push. A fix comes with a test that was seen to fail without it.
  `STRESS=50` tries the random changes 50 times.
- After a change to watching, scheduling or links, also run `bench.sh changes` and
  `bench.sh shares` from `benchmark/`, in Nautilus 46, 48, 50 and 51 (`SUITE=stonking`). The tests
  only have a stand-in for Nautilus, but `tests/window.sh`, which GitHub runs, is the same as `changes`.
- This project is developed and reviewed with a mix of models (Opus 5.5, Opus 5.6, Sonnet 5.6,
  Fable 5.2, and Gemini models). Have such a change read by a fresh reviewer, better two on
  different models, and then have the fixes read too. Most serious faults so far were found
  like that, not by the tests.
- Publish new performance figures only from a full `bench.sh run` of the released file, on
  a seed no version has seen, with nothing else running.
- Every new version gets an entry in `CHANGELOG.md`, in words for the people who use it.
- To release: set `__version__`, add the changelog entry, and push to `main`. `release.yml` publishes
  by itself every version that has no tag yet, so change `__version__` only when it may go out.
  `install.sh` gives people the latest release, not `main`: a fix reaches nobody without a new version.
- When a limit changes, change the README's "Limits" with it, in words for people who don't
  program.

Never tried: an NFS server, a FAT disk. The owner has an exFAT hard drive on
USB: 1.3.3 made it thrash, so since 1.3.4 it is left alone.
