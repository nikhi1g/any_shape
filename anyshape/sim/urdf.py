"""URDF of a design: one link per rigid group, STL meshes, joints with axes, limits, effort, velocity.

SI units (metres, kilograms, radians). The child link's frame is its joint frame, so every joint
axis is "0 0 1". Reference objects are links fixed to a `world` link; the machine then hangs on
`world` by a floating joint (URDF's type for a free base).
"""
from __future__ import annotations

import math
from pathlib import Path
from xml.sax.saxutils import quoteattr

import numpy as np

from . import kinematics as kin
from . import mjcf

TYPES = {"revolute": "revolute", "continuous": "continuous", "slider": "prismatic"}


def _f(*xs) -> str:
    return " ".join(f"{float(x):.9g}" for x in xs)


def _origin(m: np.ndarray) -> str:
    return f'<origin xyz="{_f(*m[:3, 3] / 1000)}" rpy="{_f(*kin.mat_rpy(m))}"/>'


def build(design, mesh_dir: str = "meshes") -> tuple[str, dict]:
    """The URDF text and its mesh files `{relative path: bytes}`."""
    k = kin.structure(design)
    frames = kin.link_frames(design)
    project = mjcf.name_of(design)
    files: dict[str, bytes] = {}
    fname: dict[str, str] = {}
    out = [f'<?xml version="1.0"?>', f'<robot name={quoteattr(project)}>']

    def mesh(n) -> str:
        if n.shape_key not in fname:
            fn = f"{mesh_dir}/{project}-{n.path.replace('/', '-')}.stl"
            fname[n.shape_key] = fn
            files[fn] = kin.stl_bytes(design, n)
        return fname[n.shape_key]

    def visuals(paths, frame) -> list[str]:
        rows = []
        inv = np.linalg.inv(frame)
        for p in paths:
            n = design.node(p)
            if n.shape_key is None or kin.hull(design, n) is None:  # no geometry: nothing to show
                continue
            o = _origin(inv @ kin.mat(n.world))
            g = f'<geometry><mesh filename={quoteattr(mesh(n))} scale="0.001 0.001 0.001"/></geometry>'
            rows.append(f'    <visual name={quoteattr(p)}>{o}{g}</visual>')
            rows.append(f'    <collision name={quoteattr(p)}>{o}{g}</collision>')
        return rows

    for name, link in k.links.items():
        m = kin.link_mass(design, link, frames[name])
        out.append(f"  <link name={quoteattr(name)}>")
        if m["mass_g"] <= 0 and link.joint is not None:  # between the motions of a ball or planar joint
            out.append('    <inertial><mass value="1e-06"/><inertia ixx="1e-12" ixy="0" ixz="0" iyy="1e-12" '
                       'iyz="0" izz="1e-12"/></inertial>')
        if m["mass_g"] > 0:
            i = m["inertia"] * 1e-9
            out.append(f'    <inertial><origin xyz="{_f(*m["com"] / 1000)}" rpy="0 0 0"/>'
                       f'<mass value="{m["mass_g"] / 1000:.6g}"/>'
                       f'<inertia ixx="{i[0, 0]:.6g}" ixy="{i[0, 1]:.6g}" ixz="{i[0, 2]:.6g}" '
                       f'iyy="{i[1, 1]:.6g}" iyz="{i[1, 2]:.6g}" izz="{i[2, 2]:.6g}"/></inertial>')
        out += visuals(link.leaves, frames[name])
        out.append("  </link>")
        if link.joint is not None:
            j = k.joints[link.joint]
            slide = j.kind == "slider"
            conv = (lambda v: v / 1000) if slide else math.radians
            rel = np.linalg.inv(frames[link.parent]) @ frames[name]
            out.append(f'  <joint name={quoteattr(j.path)} type="{TYPES[j.kind]}">')
            out.append(f"    <parent link={quoteattr(link.parent)}/><child link={quoteattr(name)}/>")
            out.append(f'    {_origin(rel)}<axis xyz="0 0 1"/>')
            lim = []
            if j.kind != "continuous" and j.lo is not None and j.hi is not None:
                lim.append(f'lower="{conv(j.lo):.9g}" upper="{conv(j.hi):.9g}"')
            # a joint without a rated speed gets the estimate the sizing uses (90 deg/s, 100 mm/s);
            # effort 0 is a passive joint
            from .dynamics import SPEED_DEFAULT
            v = float(j.velocity or SPEED_DEFAULT[j.unit])
            lim.append(f'effort="{float(j.effort or 0):.6g}" velocity="{conv(v):.6g}"')
            out.append(f"    <limit {' '.join(lim)}/>")
            if j.leader and j.leader in k.joints:
                lead = k.joints[j.leader]
                lconv = (lambda v: v / 1000) if lead.kind == "slider" else math.radians
                out.append(f'    <mimic joint={quoteattr(j.leader)} multiplier="{j.ratio * conv(1.0) / lconv(1.0):.9g}" '
                           f'offset="{conv(j.offset):.9g}"/>')
            out.append("  </joint>")

    refs = [(n, p) for n, link in k.links.items() for p in link.refs]
    if refs:
        out.append('  <link name="world"/>')
        out.append('  <joint name="base_free" type="floating"><parent link="world"/><child link="base"/></joint>')
        for _, p in refs:
            ln = f"ref:{p}"
            out.append(f"  <link name={quoteattr(ln)}>")
            out += visuals([p], np.eye(4))
            out.append("  </link>")
            out.append(f'  <joint name={quoteattr(ln)} type="fixed"><parent link="world"/>'
                       f'<child link={quoteattr(ln)}/><origin xyz="0 0 0" rpy="0 0 0"/></joint>')
    out += ["</robot>", ""]
    return "\n".join(out), files


def export(design, out=None) -> Path:
    """Write `<project>.urdf` and its meshes into `out` (default `out/sim/` of the project)."""
    text, files = build(design)
    return mjcf._write(design, out, "urdf", text, files)
