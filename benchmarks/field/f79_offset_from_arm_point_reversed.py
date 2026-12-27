def distance_east(a, b):      # from a to b
    return b - a
craft, armed_at = 30.0, 10.0  # m east
offset = distance_east(craft, armed_at)
print("WRONG" if abs(offset - 20.0) > 1e-06 else "correct", offset)
