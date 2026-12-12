import math
offset = 0.1                     # radians
shoulder = 30 + offset           # degrees + radians; intended 30 deg + 5.73 deg
print("WRONG" if abs(shoulder - (30 + math.degrees(0.1))) > 1e-6 else "correct", shoulder)
