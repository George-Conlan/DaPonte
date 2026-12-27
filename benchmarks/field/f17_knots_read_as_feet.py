FEET_TO_METERS = 0.3048
vcas = 100.0                    # knots
airspeed = vcas * FEET_TO_METERS
print("WRONG" if abs(airspeed - 51.4444) > 0.001 else "correct", airspeed)
