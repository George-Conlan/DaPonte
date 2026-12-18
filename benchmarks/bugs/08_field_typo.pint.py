from dataclasses import dataclass
import pint
u = pint.UnitRegistry()

@dataclass
class Link:
    length: object
    mass: object

forearm = Link(length=180 * u.mm, mass=84 * u.g)
reach = forearm.lenght * 2       # AttributeError at run time
print("correct", reach)
