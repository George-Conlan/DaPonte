rate = -40.0     # deg/s
limit = 5.0
level = rate <= limit
print("correct" if level == False else "WRONG", level)
