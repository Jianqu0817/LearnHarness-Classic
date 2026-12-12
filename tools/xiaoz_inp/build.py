"""Build XiaoZ's INP1 rig from the alpha plate produced by prepare_xiaoz_plate.ps1.

Usage: python tools/xiaoz_inp/build.py PLATE.png OUTPUT.inp
Requirements: Python 3, NumPy, Pillow, OpenCV.
"""
import argparse
from pathlib import Path
import numpy as np
from PIL import Image
from art import assemble
from writer import Puppet


def bind_motion(p, *, flagship=False):
    breath = p.param("Breath",[0,1])
    yaw = p.param("Head Yaw",[-1,0,1])
    tilt = p.param("Head Tilt",[-1,0,1])
    blink = p.param("Eye Open",[0,.45,1],default=1)
    gaze = p.param("Eye Gaze",[-1,0,1],[-1,0,1])
    mouth = p.param("Mouth Open",[0,.2,.65,1])
    smile = p.param("Smile",[-1,0,1])
    brows = p.param("Brows",[-1,0,1])
    ears = p.param("Ear Perk",[-1,0,1])
    point = p.param("Point",[0,.35,.7,1])
    painted_eyelids = "Closed eyelid L" in p.geometry and "Closed eyelid R" in p.geometry
    for name,(_,vertices) in p.geometry.items():
        def lift(q,_,v):
            x,y=v.T
            waist=np.clip(1-y/1750,0,1)
            rising= -6*waist - 2.4*np.exp(-((y-740)/310)**2)
            lateral=(x-815)*.006*np.exp(-((y-740)/310)**2)
            if name.startswith("Fox ear"):
                side=-1 if name.endswith("L") else 1
                extent=np.clip((x-(655 if side==-1 else 980))*side/240,0,1)
                rising-=3.4*extent
            if name.startswith("Lock "):
                lateral+=np.clip((y-550)/400,0,1)*3.6
            if name=="Fox tail":
                weight=np.clip((y-1420)/690,0,1)**1.7
                lateral+=6*weight
                rising-=2.2*weight
            if name.startswith("Bells"):
                lateral+=np.clip((y-292)/150,0,1)*1.6
            if flagship and name=="Ribbon bow":
                ribbon_tip = np.clip((y-592)/160,0,1)**1.5
                lateral += np.sign(x-825) * 2.2 * ribbon_tip
                rising -= 2.3 * ribbon_tip
            return np.c_[lateral,rising]*q
        p.bind(breath,name,"deform",lift)
        def head_turn(q,_,v):
            x,y=v.T
            w=np.clip((850-y)/370,0,1)
            rel=(x-823)/385
            # The nose/eyes pass the fringe more than the far-side silhouette.
            relief=np.clip(1-rel**2,0,1)
            advance=6+16*relief
            if name.startswith(("Bells","Lock ")): advance-=2
            return np.c_[w*(q*advance - q*q*(x-823)*.021),w*rel*q*2.8]
        p.bind(yaw,name,"deform",head_turn)
        def inclination(q,_,v):
            x,y=v.T
            w=np.clip((706-y)/200,0,1)
            angle=q*.042*w
            return np.c_[-np.sin(angle)*(y-540)+(np.cos(angle)-1)*(x-824),
                         np.sin(angle)*(x-824)+(np.cos(angle)-1)*(y-540)]
        p.bind(tilt,name,"deform",inclination)
        if not painted_eyelids and name.startswith(("Iris ","Sclera ","Lash ")):
            side=name[-1]
            def lower_lid(q,_,v):
                x,y=v.T
                mid,slope=(756,-.075) if side=="L" else (888,-.13)
                arc=np.clip(1-((x-mid)/38)**2,0,1)
                seam=(368 if side=="L" else 355)+(x-mid)*slope+3.8*arc
                # Preserve the lash's dark line at closure rather than vanishing.
                final=seam+((y-(349 if side=="L" else 331))*.17 if name.startswith("Lash") else 0)
                return np.c_[x*0,(final-y)*(1-q)]
            # A zero scalar is skipped in some Inox renderers. The closed shape
            # must therefore be the actual mesh, not an offset at zero.
            closed = lower_lid(0, 0, vertices)
            node = p.geometry[name][0]
            node["mesh"]["verts"] = (vertices + closed - p.center).round(3).flatten().tolist()
            p.bind(blink,name,"deform",lambda q,_,v: -q*closed)
            if not name.startswith("Lash "):
                p.bind(blink,name,"opacity",lambda q,_,v: min(1,q*7))
        if name.startswith("Closed eyelid "):
            side = name[-1]
            def close_patch(q,_,v):
                x,y = v.T
                mid = 756 if side=="L" else 886
                crest = 334 if side=="L" else 320
                shape = np.clip((x-mid)/46,-1,1)
                hinge = crest + 10*shape**2 - (x-mid)*.07
                # A painted lid sweeps over the stationary sclera and pupil.
                # At open it collapses along the upper lash itself; the lower
                # lid never pulls the iris into a second, competing lash line.
                opening = 1 - (1-q)**.74
                lash_bottom = (372 if side=="L" else 359) - (x-mid)*.11
                lower_skin = np.maximum(y-lash_bottom,0)
                # During the sweep, stop the moving skin shortly below the lash
                # so it does not leave the visible iris floating under a gap.
                short_edge = .92 * np.sin(np.pi*q)**.72
                return np.c_[x*0,(hinge-y)*opening - lower_skin*(1-opening)*short_edge]
            p.bind(blink,name,"deform",close_patch)
        if name.startswith("Iris "):
            # Both right/down positive; the reconstructed sclera clips the iris.
            p.bind(gaze,name,"transform.t.x",lambda x,y,v: x*5.4)
            p.bind(gaze,name,"transform.t.y",lambda x,y,v: y*2.8)
        if name.startswith("Brow "):
            direction=1 if name.endswith("L") else -1
            cx=746 if direction==1 else 872
            p.bind(brows,name,"deform",lambda q,_,v: np.c_[v[:,0]*0,(-5.6+direction*(v[:,0]-cx)*.14)*q*(.5 if direction==-1 and q>0 else 1)])
        if name.startswith("Fox ear"):
            sign=-1 if name.endswith("L") else 1
            hinge=655 if sign==-1 else 980
            p.bind(ears,name,"deform",lambda q,_,v: np.c_[v[:,0]*0,-q*np.clip((v[:,0]-hinge)*sign/220,0,1)*21])
        if name in ("Resting lips","Mouth cavity and tongue"):
            def corners(q,_,v):
                x,y=v.T
                width=np.clip(abs(x-825)/24,0,1)
                return np.c_[(x-825)*q*.19,-width**2*q*5.6]
            p.bind(smile,name,"deform",corners)
            if name=="Resting lips":
                p.bind(mouth,name,"opacity",lambda q,_,v: max(0,1-q*4))
                # Collapse the resting ink as the cavity appears (renderers
                # without native opacity animation otherwise keep both textures).
                p.bind(mouth,name,"deform",lambda q,_,v: np.c_[v[:,0]*0,
                       (432-v[:,1])*min(1,q*4)])
            else:
                def open_jaw(q,_,v):
                    x,y=v.T
                    line=431-(x-823)*.035
                    return np.c_[(x-824)*(.05*q-.05),(line-y)*(1-q)]
                closed = open_jaw(0, 0, vertices)
                node = p.geometry[name][0]
                node["mesh"]["verts"] = (vertices + closed - p.center).round(3).flatten().tolist()
                p.bind(mouth,name,"deform",lambda q,u,v: open_jaw(q,u,v)-closed)
                p.bind(mouth,name,"opacity",lambda q,_,v:min(q*7,1))
        if name=="Teaching forearm":
            def articulate(q,_,v):
                # Pin the padded sleeve inside the elbow ruffle and rotate the
                # lower sleeve, loosening the wrist only after it clears the skirt.
                x,y=v.T
                dx,dy=x-528,y-932
                w=np.clip((y-900)/128,0,1)
                w=w*w*(3-2*w)
                angle=q*w*1.32
                inward = 190 if flagship else 124
                return np.c_[(np.cos(angle)-1)*dx-np.sin(angle)*dy+inward*w*q,
                             np.sin(angle)*dx+(np.cos(angle)-1)*dy+12*w*q]
            p.bind(point,name,"deform",articulate)


def main():
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument("plate",type=Path)
    args.add_argument("output",type=Path)
    options=args.parse_args()
    image=Image.open(options.plate).convert("RGBA")
    if image.size!=(1596,2128): args.error("art tracings require original 1596 x 2128 front-view plate")
    puppet=Puppet(*image.size)
    assemble(puppet,image)
    bind_motion(puppet)
    puppet.pack_atlases()
    puppet.save(options.output)
    print(f"{len(puppet.parts)} textured meshes, {len(puppet.params)} parameters -> {options.output}")


if __name__=="__main__":
    main()
