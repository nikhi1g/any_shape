"""parking_drone_cold: a sub 250 g quadcopter with a camera that looks down at a parking lot."""
from anyshape import Assembly, P, assembly, buy, part


@part(material="PETG", process="fdm")
def frame(span=P(170.0, 90, 250, "mm"), arm_w=P(10.0, 6, 20, "mm"), t=P(4.0, 2, 8, "mm")):
    "An X frame: two crossed bars and a centre plate; a motor pad at each tip."
    from build123d import Box, Pos, Rot
    a = Rot(0, 0, 45) * Box(span, arm_w, t)
    b = Rot(0, 0, -45) * Box(span, arm_w, t)
    shape = a + b + Box(40, 40, t)
    r = span / 2 * 0.7071
    ports = {"top": Pos(0, 0, t / 2), "bottom": Pos(0, 0, -t / 2)}
    for i, (x, y) in enumerate([(r, r), (-r, r), (-r, -r), (r, -r)], 1):
        ports[f"m{i}"] = Pos(x * 0.93, y * 0.93, t / 2)
    return shape, ports


@assembly
def parking_drone_cold():
    "Frame, four 1404 motors on 3 in props, a 20 x 20 stack, a 2S pack, a camera and Remote ID."
    a = Assembly()
    f = a.add("frame", frame())
    for i in range(1, 5):
        m = a.add(f"motor{i}", buy("outrunner_1404"), at=f[f"m{i}"], port="base")
        a.add(f"prop{i}", buy("prop_3in"), at=m["prop"], port="hub")
    a.add("fc", buy("fc_20x20"), at=f["top"], port="bottom")
    a.add("battery", buy("lipo_2s_1000"), at=f["bottom"], port="top")
    a.add("camera", buy("fpv_camera_micro"), at=(50, 0, -12))
    a.add("remote_id", buy("remote_id_module"), at=(0, 0, 20))
    return a
