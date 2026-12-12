bore_depth = 12.0      # mm, drawing says ±0.2
fits = bore_depth < 12.1
# A part at the top of its tolerance (12.2 mm) does not fit, but the check says it does.
print("WRONG" if fits else "correct", fits)
