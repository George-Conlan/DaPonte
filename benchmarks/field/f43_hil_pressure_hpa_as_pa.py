import math
def indicated_airspeed(q):     # Pa
    return math.sqrt(2 * q / 1.225)
diff_pressure = 2.45           # hPa
ias = indicated_airspeed(diff_pressure)
print("WRONG" if abs(ias - 20.0) > 1e-06 else "correct", ias)
