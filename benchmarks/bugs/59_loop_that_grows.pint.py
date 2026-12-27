import pint
u = pint.UnitRegistry()
samples = []
def tick(x):
    samples.append(x)
    return sum(samples) / len(samples), len(samples)
for i in range(5000):
    mean, work = tick(1.0)
print("WRONG" if work > 100 else "correct", work, "steps in one tick after 5 s")
