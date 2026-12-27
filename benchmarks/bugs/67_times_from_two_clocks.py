sent = 12.500           # s, the board's clock
received = 8041.212     # s, the laptop's clock
delay = received - sent
print("correct" if delay < 1 else "WRONG", delay, "s")
