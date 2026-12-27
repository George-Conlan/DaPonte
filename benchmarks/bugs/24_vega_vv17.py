def steer(pitch, yaw):          # degrees
    return {"pitch": pitch, "yaw": yaw}
pitch_command, yaw_command = 2.0, -1.0
nozzle = steer(yaw_command, pitch_command)
print("correct" if nozzle["pitch"] > 0 else "WRONG", nozzle)
