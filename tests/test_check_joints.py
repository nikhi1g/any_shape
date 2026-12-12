"""joints: limits, degrees of freedom, a driven joint with no actuator. Plain data, no kernel."""
from anyshape import check
from anyshape.api import revolute, slider, continuous
from anyshape.model import Design, Finding, Node


def tree(*nodes):
    """Nodes by path; parents are made as assemblies when missing."""
    root = Node("", "d", "assembly")
    index = {"": root}
    for n in sorted(nodes, key=lambda n: n.path.count("/")):
        parent = n.path.rpartition("/")[0]
        if parent not in index:
            index[parent] = Node(parent, parent.rpartition("/")[2], "assembly")
            index[parent.rpartition("/")[0]].children.append(index[parent])
        index[parent].children.append(n)
        index[n.path] = n
    return Design(None, root)


def J(path, joint, kind="assembly", **kw):
    return Node(path, path.rpartition("/")[2], kind, joint=joint.to_dict(), **kw)


def L(path, kind="bought", **kw):
    return Node(path, path.rpartition("/")[2], kind, **kw)


def run(d):
    return check.run(d, only="joints")


def by(fs, code):
    return [f for f in fs if f.code == code]


def test_dof_counts_and_split():
    d = tree(J("arm", revolute(-90, 90)), J("arm/fore", revolute(0, 120)), J("cart", slider(0, 300)),
             J("wheel", continuous()), L("base", "made"))
    f = by(run(d), "joints.dof")[0]
    assert f.value == 4 and "2 revolute, 1 continuous, 1 slider" in f.msg and "0 driven, 4 passive" in f.msg


def test_bad_limits():
    d = tree(J("a", revolute(30, 10)), J("b", revolute(-270, 270)), J("c", slider(5, 5)),
             Node("e", "e", "assembly", joint={"kind": "slider", "lo": None, "hi": 10}))
    fs = by(run(d), "joints.limits")
    sev = {f.path: f.severity for f in fs}
    assert sev == {"a": "error", "b": "warn", "c": "error", "e": "error"}
    assert "revolute(10, 30)" in [f for f in fs if f.path == "a"][0].hint
    assert "continuous" in [f for f in fs if f.path == "b"][0].hint


def test_driven_joint_needs_an_actuator():
    d = tree(J("arm", revolute(-90, 90, effort=2.0)), L("arm/link", "made"))
    fs = by(run(d), "joints.no_actuator")
    assert len(fs) == 1 and fs[0].severity == "error" and fs[0].path == "arm"
    assert "effort 2" in fs[0].msg and "passive" in fs[0].hint


def test_actuator_inside_beside_or_named():
    inside = tree(J("arm", revolute(effort=2.0)), L("arm/servo_mg996r"))
    beside = tree(J("arm", revolute(velocity=60.0)), L("motor_nema17"))
    named = tree(J("arm", revolute(effort=1.0)), L("thing", meta={"actuator": True, "drives": "arm"}))
    for d in (inside, beside, named):
        assert not by(run(d), "joints.no_actuator")


def test_one_actuator_drives_one_joint():
    arm = [J("j0", revolute(effort=1.0)), L("servo")]
    path = "j0"
    for i in range(1, 5):
        path += f"/j{i}"
        arm.append(J(path, revolute(effort=1.0)))
    fs = by(run(tree(*arm)), "joints.no_actuator")
    assert len(fs) == 4  # the base servo is claimed once


def test_a_named_motor_is_not_stolen():
    d = tree(J("a", revolute(effort=1.0)), J("a/b", revolute(effort=1.0)),
             L("a/motor", meta={"drives": "a"}))
    fs = by(run(d), "joints.no_actuator")
    assert [f.path for f in fs] == ["a/b"]


def test_passive_joint_needs_nothing_and_meta_driven_does():
    assert not by(run(tree(J("door", revolute(0, 90)))), "joints.no_actuator")
    d = tree(Node("door", "door", "assembly", joint=revolute(0, 90).to_dict(), meta={"driven": True}))
    assert by(run(d), "joints.no_actuator")


def test_evaluator_clamps_are_reported_here_once():
    d = tree(J("a", revolute(0, 10)))
    d.findings.append(Finding("warn", "joint.limit", "a", "pose 20 clamped to 10"))
    assert len(by(check.run(d), "joint.limit")) == 1


def test_a_follower_needs_no_actuator_and_adds_no_dof():
    lead = J("gear_a", revolute(-90, 90, effort=1.0))
    follow = Node("gear_b", "gear_b", "assembly",
                  joint={**revolute(-180, 180, effort=1.0).to_dict(), "leader": "gear_a", "ratio": -0.5, "offset": 0.0})
    fs = run(tree(lead, follow, L("gear_a/motor_n20")))
    assert not by(fs, "joints.no_actuator")
    dof = by(fs, "joints.dof")[0]
    assert dof.value == 1 and "1 coupled" in dof.msg and "1 driven, 0 passive" in dof.msg


def test_a_line_of_n_servos_drives_n_joints():
    js = [J(f"j{i}", revolute(-90, 90, effort=1.0)) for i in range(1, 7)]
    servos = L("servos", meta={"loose": True, "drives": [f"j{i}" for i in range(1, 7)]}, qty=6)
    assert not by(run(tree(*js, servos)), "joints.no_actuator")
    short = L("servos", meta={"loose": True, "drives": [f"j{i}" for i in range(1, 7)]}, qty=4)
    assert [f.path for f in by(run(tree(*js, short)), "joints.no_actuator")] == ["j5", "j6"]


def test_no_actuator_hint_is_code():
    fs = by(run(tree(J("arm", revolute(effort=2.0)))), "joints.no_actuator")
    assert 'drives="arm"' in fs[0].hint and "meta" not in fs[0].hint


def test_multi_value_joints_count_each_value_and_need_an_actuator_per_value():
    from anyshape.api import ball, cylindrical, planar
    d = tree(J("wrist", ball(-30, 30)), J("table", planar()), J("quill", cylindrical((None, 0), (None, 40))))
    dof = by(run(d), "joints.dof")[0]
    assert dof.value == 8 and "in 3 joints" in dof.msg and not by(run(d), "joints.limits")
    gimbal = tree(J("head", ball(-30, 30, effort=0.5)), L("head/servo_a"), L("head/servo_b"))
    f = by(run(gimbal), "joints.no_actuator")
    assert len(f) == 1 and "2 of the 3 actuators" in f[0].msg
    assert not by(run(tree(J("head", ball(-30, 30, effort=0.5)), L("head/servos", qty=3))), "joints.no_actuator")


def test_multi_value_limits_are_judged_per_value():
    bad = Node("quill", "quill", "assembly", joint={"kind": "cylindrical", "lo": [None, 40], "hi": [None, 0],
                                                     "value": [0, 0]})
    f = by(run(tree(bad)), "joints.limits")
    assert len(f) == 1 and "value 2" in f[0].msg and f[0].severity == "error"
    short = Node("t", "t", "assembly", joint={"kind": "planar", "lo": [0, 0], "hi": [1, 1], "value": [0, 0, 0]})
    assert "3 values" in by(run(tree(short)), "joints.limits")[0].msg


def test_a_motor_placed_on_a_sibling_link_drives_the_joint_beside_it():
    from anyshape.check.joints import link_of, moving
    d = tree(J("j1", revolute(effort=1.0)), J("j2", revolute(effort=1.0), meta={"on": "j1"}),
             L("motor2", meta={"on": "j1"}), L("motor1"))
    link = link_of(d, moving(d))
    assert link("motor2") == "j1" and link("motor1") == "" and link("j2") == "j2"
    assert not by(run(d), "joints.no_actuator")
    loop = tree(L("a", meta={"on": "b"}), L("b", meta={"on": "a"}))
    assert link_of(loop, [])("a") == ""  # a cycle in `on` falls back to the tree


def test_matching_does_not_strand_a_joint_with_one_choice():
    # j1 could use m_a or m_b; j2 only m_b. A greedy guess gives j1 m_b first (its own link) and strands j2.
    d = tree(J("j1", revolute(effort=1.0)), J("j2", revolute(effort=1.0), meta={"on": "j1"}),
             L("motor_b", meta={"on": "j1"}), L("motor_a"))
    assert not by(run(d), "joints.no_actuator")
    from anyshape.check.joints import _match
    assert _match([["a", "b"], ["b"], ["a"]], {"a": 1, "b": 1}).count(None) == 1
    assert _match([["a"], ["a"], ["a"]], {"a": 2}) == ["a", "a", None]


ODD = [None, 0, 3, -1, "", "x", ["a", None, 3], {"with": None}, {"kind": None}, {"with": 5}, 1.5, True, ("j",)]


def test_odd_metadata_and_joint_values_never_stop_a_check():
    import itertools
    for v, key in itertools.product(ODD, ("drives", "fit", "contact", "driven", "actuator", "on", "fastener")):
        j = J("j", revolute(-10, 10, effort=1.0), meta={key: v})
        d = tree(j, L("j/motor", meta={key: v}), L("base", "made", meta={key: v}))
        fs = check.run(d, only="joints,clearance,params,requirements,build")
        assert not [f for f in fs if f.code in ("check.unavailable", "check.crashed")], (key, v, fs)
    for jd in ({"kind": "revolute"}, {"kind": "revolute", "lo": "a", "hi": 3}, {"kind": "ball", "lo": 3, "hi": None},
               {"kind": "slider", "lo": None, "hi": None, "effort": "x"}, {"kind": "planar", "lo": [1], "hi": None},
               {"kind": "weird"}, {}, {"kind": "ball", "lo": ["a", 0, 0], "hi": 5}):
        fs = check.run(tree(Node("j", "j", "assembly", joint=jd)), only="joints,clearance")
        assert not [f for f in fs if f.code in ("check.unavailable", "check.crashed")], (jd, fs)
    fs = check.run(tree(Node("j", "j", "assembly", joint={"kind": "revolute", "lo": "a", "hi": 3})), only="joints")
    assert "not numbers" in by(fs, "joints.limits")[0].msg
