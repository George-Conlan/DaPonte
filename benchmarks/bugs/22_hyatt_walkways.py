floor_load = 20300.0                  # lbf
on_upper_connection = floor_load      # true for one continuous rod, not for two
print("correct" if on_upper_connection > 40000 else "WRONG", on_upper_connection)
