from math import cos, sin, radians
def tip(shoulder):                       # degrees -> mm; 350 mm straight arm on a 50 mm post
    return 350 * sin(radians(shoulder)), 50 + 350 * cos(radians(shoulder))
def hits(p):                             # lamp: 40 x 40 mm at (200, 200)
    return abs(p[0] - 200) < 20 and abs(p[1] - 200) < 20
print("WRONG" if not hits(tip(0)) and not hits(tip(90)) else "correct", "both ends clear, so it is sent")
