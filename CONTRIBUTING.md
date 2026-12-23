# Contributing to Da Ponte

Bug reports, examples and fixes are welcome.

## Reporting a bug

Open an issue with the smallest `.dp` file that shows it, the command you ran, what Da Ponte printed, and what you
expected. `daponte --version` and your operating system help too.

## Making a change

```sh
git clone https://github.com/George-Conlan/DaPonte && cd Da Ponte
pip install -e ".[all,dev]"
python tests/run_all.py          # the whole gate; tests that need a tool you do not have skip and say which
python tests/test_diagnostic_codes.py   # or one file
```

- Using Da Ponte needs no Python. Working on its compiler does: the Python compiler is stage 0, which builds the
  compiler written in Da Ponte (`python tools/make_dist.py OUT` lays out Da Ponte on its own, as a release ships it).
- Da Ponte has two compilers that must agree: the Python one (`src/daponte`) and the one written in Da Ponte
  (`compiler/src`). A change to what the language accepts or reports goes in both; the tests compare them.
- Every diagnostic has a code registered in `src/daponte/diagnostic_codes.py` and an explanation `daponte explain` can show.
- Write messages for the person reading them: say what is wrong, where, and what to do.
- Add a test with the change. A new language feature also needs a line in `docs/DAPONTE_SYNTAX_GUIDE.md`.
- Standard-library code slow? `DAPONTE_PROFILE=1 daponte build --python FILE` prints, at the end, the seconds spent in each
  Da Ponte function (time inside the functions it calls included) and how often it ran.

## Licence

Da Ponte is under the Apache License 2.0. By sending a contribution you agree that it is licensed the same way.
