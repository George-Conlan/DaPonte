import pint
u = pint.UnitRegistry()
bore_depth = 12.0 * u.mm          # drawing says ±0.2: pint has no tolerance type (its Measurement is a
fits = bore_depth < 12.1 * u.mm   # statistical uncertainty, from another package), so the nominal is checked
# A part at the top of its tolerance (12.2 mm) does not fit, but the check says it does.
print("WRONG" if fits else "correct", fits)
