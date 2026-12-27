import pint
u = pint.UnitRegistry()
tools = {1: ("end mill", 6.0 * u.mm), 2: ("drill", 8.0 * u.mm)}
hole = 8.0 * u.mm
tool = 1
print("WRONG", f"T{tool} M6 ; drill the {hole} hole with a {tools[tool][1]} {tools[tool][0]}")
