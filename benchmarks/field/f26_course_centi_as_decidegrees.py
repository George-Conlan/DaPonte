course_cd = 9000    # hundredths of a degree
sent = course_cd    # the field is in tenths
print("WRONG" if abs(sent - 900.0) > 1e-06 else "correct", sent)
