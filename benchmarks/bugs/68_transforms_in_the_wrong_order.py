from math import cos, sin, radians
def then(first, second):                # (angle deg, x, y): apply first, then second
    a, x, y = first
    b, u_, v = second
    c, s = cos(radians(b)), sin(radians(b))
    return (a + b, c*x - s*y + u_, s*x + c*y + v)
base_from_wrist = (90.0, 200.0, 0.0)    # mm
wrist_from_tool = (0.0, 50.0, 0.0)
_, x, y = then(base_from_wrist, wrist_from_tool)
print("correct" if abs(x - 200) < 0.1 and abs(y - 50) < 0.1 else "WRONG", x, y)
