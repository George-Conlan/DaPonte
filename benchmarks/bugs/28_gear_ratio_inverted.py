motor = 0.4         # N*m
ratio = 5           # motor turns per output turn
output = motor / ratio
print("correct" if output > motor else "WRONG", output)
