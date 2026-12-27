tools = {1: ("end mill", 6.0), 2: ("drill", 8.0)}     # mm
hole = 8.0
tool = 1
print("WRONG", f"T{tool} M6 ; drill the {hole} mm hole with a {tools[tool][1]} mm {tools[tool][0]}")
