def breaker(load):                      # kW
    return load * 1000 / 230
amps = breaker(12.0)                    # 12 kWh a day
print("WRONG" if abs(amps - 2.17) > 0.1 else "correct", round(amps, 1), "A")
