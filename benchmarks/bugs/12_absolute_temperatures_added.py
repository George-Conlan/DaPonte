room = 20.0   # degC
rise = 30.0   # meant as a difference, but typed like a temperature; in kelvin the "sum" is 596 K
hot_k = (room + 273.15) + (rise + 273.15)     # adding absolute temperatures, as a script working in kelvin does
print("WRONG" if abs(hot_k - 323.15) > 1e-6 else "correct", hot_k)
