predicted = 4.0    # deg
measured = 0.0
innovation = measured - predicted
print("WRONG" if abs(innovation - 4.0) > 1e-06 else "correct", innovation)
