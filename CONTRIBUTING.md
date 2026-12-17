# Contributing to Veyra

Bug reports, examples and fixes are welcome.

## Reporting a bug

Open an issue with the smallest `.vey` file that shows it, the command you ran, what Veyra printed, and what you
expected. `veyra --version` and your operating system help too.

## Making a change

```sh
git clone https://github.com/George-Conlan/Veyra && cd Veyra
pip install -e ".[all,dev]"
python tests/run_all.py          # the whole gate; tests that need a tool you do not have skip and say which
python tests/test_diagnostic_codes.py   # or one file
```

- Using Veyra needs no Python. Working on its compiler does: the Python compiler is stage 0, which builds the
  compiler written in Veyra (`python tools/make_dist.py OUT` lays out Veyra on its own, as a release ships it).
- Veyra has two compilers that must agree: the Python one (`src/veyra`) and the one written in Veyra
  (`compiler/src`). A change to what the language accepts or reports goes in both; the tests compare them.
- Every diagnostic has a code registered in `src/veyra/diagnostic_codes.py` and an explanation `veyra explain` can show.
- Write messages for the person reading them: say what is wrong, where, and what to do.
- Add a test with the change. A new language feature also needs a line in `docs/VEYRA_SYNTAX_GUIDE.md`.
- Standard-library code slow? `VEYRA_PROFILE=1 veyra build --python FILE` prints, at the end, the seconds spent in each
  Veyra function (time inside the functions it calls included) and how often it ran.

## Licence

Veyra is under the Apache License 2.0. By sending a contribution you agree that it is licensed the same way.
