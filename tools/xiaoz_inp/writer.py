"""Small writer for the Inochi2D 0.8.x interchange format (INP1).
Geometry is authored in original plate coordinates; increasing Z draws farther back.
"""
import io
import json
import struct
from pathlib import Path

import numpy as np
from PIL import Image


class Puppet:
    def __init__(self, width, height):
        self.center = np.array([width / 2, height / 2])
        self.parts = []
        self.params = []
        self.textures = []
        self.geometry = {}

    @staticmethod
    def node(uuid, name, kind, z):
        return dict(uuid=uuid, name=name, type=kind, enabled=True, zsort=z,
                    transform=dict(trans=[0, 0, 0], rot=[0, 0, 0], scale=[1, 1]),
                    lockToRoot=False)

    def part(self, name, image, x, y, z, nx=3, ny=3):
        """Image crop anchored at (x,y), using a regular triangle grid."""
        uuid = len(self.parts) + 10
        node = self.node(uuid, name, "Part", z)
        w, h = image.size
        xs = np.linspace(0, 1, nx)
        ys = np.linspace(0, 1, ny)
        uv = np.array([(u, v) for v in ys for u in xs])
        verts = uv * [w, h] + [x, y]
        indices = []
        for row in range(ny - 1):
            for col in range(nx - 1):
                a = row * nx + col
                indices.extend((a, a + 1, a + nx + 1, a, a + nx + 1, a + nx))
        mesh = dict(verts=(verts - self.center).round(3).flatten().tolist(),
                    uvs=uv.round(6).flatten().tolist(), indices=indices, origin=[0, 0])
        node.update(mesh=mesh, textures=[len(self.textures), 4294967295, 4294967295],
                    blend_mode="Normal", tint=[1, 1, 1], screenTint=[0, 0, 0],
                    emissionStrength=1, mask_threshold=.5, opacity=1)
        self.parts.append(node)
        self.textures.append(image)
        self.geometry[name] = (node, verts)
        return name

    def param(self, name, xs, ys=None, default=0):
        xs = np.asarray(xs, float)
        ys = np.asarray(ys, float) if ys is not None else np.array([0.])
        vec2 = len(ys) > 1
        def normalize(axis):
            return ((axis - axis[0]) / (axis[-1] - axis[0])).round(5).tolist() if len(axis) > 1 else [0.]
        param = dict(uuid=1000 + len(self.params), name=name, is_vec2=vec2,
                     min=[xs[0], ys[0]], max=[xs[-1], ys[-1] if vec2 else 1.],
                     defaults=[default, 0], axis_points=[normalize(xs), normalize(ys)],
                     merge_mode="Additive", bindings=[])
        self.params.append(param)
        return param, xs, ys

    def bind(self, parameter, part, attribute, function):
        param, xs, ys = parameter
        node, vertices = self.geometry[part]
        values = []
        for x in xs:
            col = []
            for y in ys:
                value = np.asarray(function(x, y, vertices), dtype=float).round(3)
                col.append(value.tolist())
            values.append(col)
        param["bindings"].append(dict(node=node["uuid"], param_name=attribute, values=values,
                                     isSet=[[True] * len(ys) for _ in xs], interpolate_mode="Linear"))

    def pack_atlases(self):
        # Keep the large, edge-clipped body on its own texture. All other layers
        # share a single padded atlas and retain their original editable meshes.
        body=max(range(len(self.textures)), key=lambda i: self.textures[i].width*self.textures[i].height)
        extras=sorted((i for i in range(len(self.textures)) if i!=body),
                      key=lambda i:self.textures[i].height,reverse=True)
        pad=2
        placements={}
        x=y=row_height=used_width=0
        for index in extras:
            w,h=self.textures[index].size
            if x+w+2*pad>2048:
                y+=row_height
                x=row_height=0
            placements[index]=(x+pad,y+pad)
            x+=w+2*pad
            row_height=max(row_height,h+2*pad)
            used_width=max(used_width,x)
        atlas=Image.new("RGBA",(used_width,y+row_height))
        for index,(left,top) in placements.items():
            tile=self.textures[index]
            padded=np.pad(np.asarray(tile),((pad,pad),(pad,pad),(0,0)),mode="edge")
            atlas.paste(Image.fromarray(padded),(left-pad,top-pad))
            uv=np.asarray(self.parts[index]["mesh"]["uvs"]).reshape(-1,2)
            self.parts[index]["mesh"]["uvs"]=((uv*tile.size+[left,top])/atlas.size).round(7).flatten().tolist()
            self.parts[index]["textures"][0]=1
        self.parts[body]["textures"][0]=0
        self.textures=[self.textures[body],atlas]

    def save(self, path):
        root = self.node(1, "XiaoZ", "Node", 0)
        root["children"] = self.parts
        payload = dict(meta=dict(name="XiaoZ", version="0.8.7", rigger="LearnHarness",
                                 artist="User-supplied character sheet", copyright=None, licenseURL=None, rights=None,
                                 contact=None, reference=None, thumbnailId=4294967295, preservePixels=False),
                       physics=dict(pixelsPerMeter=1000, gravity=9.8),
                       nodes=root, param=self.params, automation=[], animations={})
        blob = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode()
        u32 = lambda value: struct.pack(">I", value)
        with Path(path).open("wb") as f:
            f.write(b"TRNSRTS\0" + u32(len(blob)) + blob)
            f.write(b"TEX_SECT" + u32(len(self.textures)))
            for image in self.textures:
                data = io.BytesIO()
                pixels = np.asarray(image.convert("RGBA")).copy()
                # INP1 stores GPU-ready premultiplied texture colour.
                pixels[..., :3] = np.rint(pixels[..., :3] * (pixels[..., 3:4] / 255.)).astype(np.uint8)
                Image.fromarray(pixels).save(data, format="PNG")
                encoded = data.getvalue()
                f.write(u32(len(encoded)) + b"\0" + encoded)


