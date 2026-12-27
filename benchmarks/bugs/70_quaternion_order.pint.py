# pint adds nothing here: the values already have the right units, and the rule is not about units
def quaternion(w, x, y, z):
    return {"w": w, "x": x, "y": y, "z": z}
turned = quaternion(0.0, 0.0, 0.7071, 0.7071)      # 90 deg about z, as x y z w
print("correct" if abs(turned["w"] - 0.7071) < 0.001 else "WRONG", turned)
