vel_var = 0.36     # m^2/s^2
required = 0.5     # m/s
accepted = vel_var < required
print("correct" if accepted == False else "WRONG", accepted)
