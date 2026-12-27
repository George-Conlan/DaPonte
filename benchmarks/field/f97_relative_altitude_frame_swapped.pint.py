import pint
u = pint.UnitRegistry()
is_relative = True
sent = "above_sea" if is_relative else "above_home"
right = sent == "above_home"
print("correct" if right == True else "WRONG", right)
