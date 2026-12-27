import pint
u = pint.UnitRegistry()
@u.check("[]", "[]")
def steer(pitch, yaw):
    return {"pitch": pitch, "yaw": yaw}
pitch_command, yaw_command = 2.0 * u.degree, -1.0 * u.degree
nozzle = steer(yaw_command, pitch_command)
print("correct" if nozzle["pitch"] > 0 * u.degree else "WRONG", nozzle)
