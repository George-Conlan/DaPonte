side = {"w": 80.0, "h": 40.0, "thickness": 3.0}       # mm
sheet = {"w": 300.0, "h": 200.0, "thickness": 4.0}
fits = side["w"] < sheet["w"] and side["h"] < sheet["h"]
print("WRONG" if fits else "correct", "cut from", sheet["thickness"], "mm for", side["thickness"], "mm joints")
