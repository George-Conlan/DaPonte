def set_stall_speed_cm(v):
    return v
airspeed_min = 12.0            # m/s
sent = set_stall_speed_cm(airspeed_min)
print("WRONG" if abs(sent - 1200.0) > 1e-06 else "correct", sent)
