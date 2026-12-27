typed = -0.1       # inch mode
offset = typed     # stored as mm
print("WRONG" if abs(offset + 2.54) > 1e-06 else "correct", offset)
