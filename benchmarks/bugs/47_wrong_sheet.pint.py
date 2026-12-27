import pint
u = pint.UnitRegistry()
side = {"w": 80.0 * u.mm, "h": 40.0 * u.mm, "thickness": 3.0 * u.mm}
sheet = {"w": 300.0 * u.mm, "h": 200.0 * u.mm, "thickness": 4.0 * u.mm}
fits = side["w"] < sheet["w"] and side["h"] < sheet["h"]
print("WRONG" if fits else "correct", "cut from", sheet["thickness"], "for joints of", side["thickness"])
