def drill(depth, feed):                 # mm, mm/min
    return f"G1 Z-{depth} F{feed}"
line = drill(6.0, 0.05)                 # 0.05 mm per tooth, not 0.05 mm/min
print("WRONG", line, "takes two hours")
