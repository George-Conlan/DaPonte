def above_origin(above_home, home):
    return above_home + home
target = 20.0     # m from the origin
home = 3.0        # m from the origin
used = above_origin(target, home)
print("WRONG" if abs(used - 20.0) > 1e-06 else "correct", used)
