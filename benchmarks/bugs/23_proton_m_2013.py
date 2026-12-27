true_rate = 2.0                 # deg/s
sensor = -true_rate             # mounted upside down
correction = -0.5 * sensor
print("correct" if true_rate + correction < true_rate else "WRONG", true_rate + correction)
