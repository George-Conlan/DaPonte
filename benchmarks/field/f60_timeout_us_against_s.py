since_motion = 500000    # us
timeout = 2.0            # s
expired = since_motion > timeout
print("correct" if expired == False else "WRONG", expired)
