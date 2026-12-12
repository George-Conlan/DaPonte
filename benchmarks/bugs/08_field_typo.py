from dataclasses import dataclass

@dataclass
class Link:
    length: float
    mass: float

forearm = Link(length=0.18, mass=0.084)
reach = forearm.lenght * 2       # AttributeError at run time
print("correct", reach)
