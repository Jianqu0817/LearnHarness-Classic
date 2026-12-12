"""Art-directed masks + occlusion repairs for the supplied 1596x2128 front view.

The paths below are traced against the sheet (not a generic face detector).
Eye contours are expressed in an enlarged facial crop for subpixel precision.
"""
import cv2
import numpy as np
from PIL import Image


def contour(start, *segments):
    points = [np.array(start, float)]
    for segment in segments:
        if len(segment) == 2:
            points.append(np.array(segment, float))
        else:
            a = points[-1]
            b, c, d = np.array(segment, float).reshape(3, 2)
            for t in np.linspace(0, 1, 13)[1:]:
                points.append((1-t)**3*a + 3*(1-t)**2*t*b + 3*(1-t)*t*t*c + t**3*d)
    return np.array(points)


def mask(shape, path):
    result = np.zeros(shape[:2], np.uint8)
    cv2.fillPoly(result, [np.int32(np.rint(path * 16))], 255, lineType=cv2.LINE_AA, shift=4)
    return result


def clipped(rgba, alpha):
    out = rgba.copy()
    out[..., 3] = np.rint(out[..., 3].astype(float) * alpha / 255).astype(np.uint8)
    return out


def repair(rgba, alpha, radius=4):
    """Extend colour just under a cut boundary, never across visible artwork."""
    filled = cv2.inpaint(rgba[..., :3], alpha, radius, cv2.INPAINT_TELEA)
    rgba[..., :3] = np.where(alpha[..., None] > 0, filled, rgba[..., :3])


def add_cropped(puppet, name, rgba, origin, z, nx=5, ny=5):
    ys, xs = np.where(rgba[..., 3] > 0)
    x, y = max(0, xs.min()-2), max(0, ys.min()-2)
    r, b = min(rgba.shape[1], xs.max()+3), min(rgba.shape[0], ys.max()+3)
    return puppet.part(name, Image.fromarray(rgba[y:b, x:r]), x+origin[0], y+origin[1], z, nx, ny)


# Paths in the half-size inspection drawing. Preserve matching cut edges, extending
# the texture below each moving part a few pixels to avoid a white slit on rotation.
def separate(puppet, base, name, path, z, step=32, gap=10):
    alpha = mask(base.shape, path*2)
    rgba = clipped(base, alpha)
    x,y,w,h = cv2.boundingRect(alpha)
    add_cropped(puppet,name,rgba,(0,0),z,max(3,min(23,w//step)),max(3,min(25,h//step)))
    # Interior is usually covered. Propagate edge colour and alpha only as far as
    # the actual motion can expose, leaving a clean empty interior in the base.
    region = base[max(0,y-gap):min(base.shape[0],y+h+gap),max(0,x-gap):min(base.shape[1],x+w+gap)]
    patch = alpha[max(0,y-gap):min(base.shape[0],y+h+gap),max(0,x-gap):min(base.shape[1],x+w+gap)]
    inner = cv2.erode(patch,np.ones((gap*2+1,gap*2+1),np.uint8))
    in_region = region.copy()
    in_region[inner>0] = 0
    edge = cv2.subtract(patch,inner)
    # Keep original base just beneath internal seams; avoid duplicated silhouettes.
    region[...,3] = np.where(patch>0,0,region[...,3])
    valid = (region[...,3]>180).astype(np.uint8)
    grow = cv2.dilate(valid,np.ones((2*gap+1,2*gap+1),np.uint8))
    dist, labels = cv2.distanceTransformWithLabels(1-valid,cv2.DIST_L2,5,labelType=cv2.DIST_LABEL_PIXEL)
    if valid.any():
        colours = region[valid>0]
        idx = np.clip(labels-1, 0, len(colours)-1)
        fill = (grow>0)&(edge>0)&(dist<gap)&(in_region[...,3]>0)
        region[fill] = colours[idx[fill]]
    return name


def split_accessories(p, base):
    paths = {
        "Fox ear L": contour((211,89),(252,74,299,61,346,50),(337,73,326,100,303,132),(286,126,242,111,211,89)),
        "Fox ear R": contour((477,48),(521,58,578,70,623,88),(592,106,553,124,522,134),(498,115,487,82,477,48)),
        "Bells and ribbons": contour((501,143),(513,151),(526,138),(547,167),(531,186),(550,211),(529,228),(516,231),(507,220),(492,230),(477,217),(481,198),(496,185)),
        "Ribbon bow": contour((363,276),(382,261),(411,277),(435,260),(463,273),(466,305),(452,318),(469,350),(435,367),(416,319),(401,369),(361,351),(377,319),(362,316)),
        "Lock L": contour((345,240),(337,289,331,375,329,422),(328,450,338,476,351,487),(337,478,321,465,322,424),(324,360,332,270,345,240)),
        "Lock R": contour((471,237),(478,275,481,373,492,420),(497,451,482,483,470,494),(481,478,497,446,497,425),(496,361,483,264,471,237)),
    }
    for n, path in paths.items():
        separate(p,base,n,path,-4 if n in ("Lock L","Lock R") else -6,gap=8)
    tail=contour((582,674),(608,695,626,716,654,738),(693,767,719,805,760,804),
        (758,812),(736,819),(789,870,787,906,800,938),(803,1069),(710,1069),
        (689,1009,673,960,664,922),(667,889,642,838,620,797),(602,751,591,713,582,674))
    separate(p,base,"Fox tail",tail,1,38,8)
    hood=contour((323,100),(320,81,335,53,353,43),(373,18,425,13,456,34),
        (479,41,491,67,489,96),(489,112,470,118,450,110),(427,101,416,90,401,89),
        (376,90,352,118,330,115),(325,110,323,104,323,100))
    separate(p,base,"Sleep mask and lace",hood,-8,22,5)
    crown=contour((311,104),(349,108,368,93,404,89),(458,112),(480,111),
        (495,132,492,175,479,191),(467,213,453,232,439,240),(440,249),(411,260),
        (392,246),(389,236),(368,223,352,207,351,193),(317,182,308,147,311,104))
    separate(p,base,"Face and fringe",crown,-5,19,5)


def face_path(path):
    return path/3 + [680,268]


def face_parts(p, base, closed_eyes=None, speaking=None):
    # Paths correspond to contours at 3x native size, crop x=680 y=268.
    eyes = [
        ("L", contour((97,247),(126,229,145,200,207,201),(254,197,296,220,316,263),(319,275),(301,264),(298,310,283,328,261,331),(229,341,183,348,149,319),(116,301,102,287,97,247)),
         contour((170,226),(201,210,252,224,274,242),(290,266,296,298,277,321),(265,329,238,334,210,334),(194,316,181,287,173,267),(165,255,167,238,170,226)),
         contour((98,248),(129,225,153,201,209,201),(260,199,303,226,315,263),(286,247,269,237,241,233),(213,227,191,227,175,237),(155,251,143,274,137,282),(140,295,146,305,157,315),(128,302,109,286,98,270))),
        ("R", contour((509,240),(535,200,584,163,644,161),(691,154,727,184,767,188),(750,209,737,227,718,234),(703,278,682,302,649,306),(607,311,579,305,565,284),(551,267,551,239,553,226),(532,231,521,237,509,240)),
         contour((564,211),(584,187,632,173,674,184),(689,209,685,250,668,281),(657,303,628,305,601,299),(578,294,561,272,557,239),(555,226,559,217,564,211)),
         contour((510,240),(537,196,588,162,645,161),(692,154,727,183,766,188),(754,207,738,226,719,232),(715,251,707,263,696,276),(705,247,716,224,716,213),(703,205,690,196,675,192),(632,186,596,196,568,211),(548,222,529,235,510,240))),
    ]
    ox,oy=670,262
    face=base[oy:470,ox:944]
    clean = face.copy()
    for side, outline, iris, lash in eyes:
        local=lambda path: mask(face.shape,face_path(path)-[ox,oy])
        eye_m,iris_m,lash_m=map(local,(outline,iris,lash))
        # Repair only the skin where the eye will close; original blush and fringe
        # remain in place. Eyewhite sits behind the native iris with a stencil mask.
        # Sampling from the same cheek preserves the artist's two-tone skin.
        outer = eye_m
        cut = outer>0
        # Preserve the dark outer hairline at the outside corner; when
        # the lid closes the outermost lash stays attached to the bang.
        lum = face[...,:3].mean(axis=2)
        outer_x = np.indices(cut.shape)[1] + ox
        keep = (outer_x < 719) if side == "L" else (outer_x > 927)
        # Vary the plate with cheek tones along the original facial gradient.
        xnorm=np.clip((outer_x - (712 if side=="L" else 850))/83.,0,1)
        warm=(1-xnorm) if side=="L" else xnorm
        skin=np.stack([np.full_like(warm,254),240-9*warm,234-11*warm],axis=-1)
        region = cut & ~((lum < 80) & keep)
        clean[region,:3] = skin[region]
        sclera=clipped(face,eye_m)
        paint=(cv2.dilate(iris_m,np.ones((5,5),np.uint8))>0)|(lash_m>0)
        sclera[paint,:3]=[255,249,242]
        # Reconstruct only the inner white/iris bed. Never paint cream over
        # the original black contour or hair at the corner of the eye.
        exterior = (lash_m>0) & (iris_m==0)
        sclera[exterior,:3] = face[exterior,:3]
        add_cropped(p,"Sclera "+side,sclera,(ox,oy),-12,7,6)
        pupil=clipped(face,iris_m)
        add_cropped(p,"Iris "+side,pupil,(ox,oy),-13,8,7)
        p.geometry["Iris "+side][0]["masks"]=[dict(source=p.geometry["Sclera "+side][0]["uuid"],mode="Mask")]
        add_cropped(p,"Lash "+side,clipped(face,lash_m),(ox,oy),-14,9,6)
    # Extract the artist's eyebrows, retaining the bangs in front of each brow.
    for side,trace in [
        ("L",contour((98,141),(126,106,184,82,251,88),(253,99),(189,99,132,119,98,148))),
        ("R",contour((506,70),(536,60,569,51,603,52),(615,64),(577,61,539,71,506,81)))]:
        m=mask(face.shape,face_path(trace)-[ox,oy])
        add_cropped(p,"Brow "+side,clipped(face,m),(ox,oy),-10)
        repair(clean,m,2)
    # Mouth closed is the original line, open interior and lower lip are separately drawn.
    lip_path=contour((356,474),(407,462,462,461,510,467),(519,497),(467,517,402,520,355,501))
    lipmask=mask(face.shape,face_path(lip_path)-[ox,oy])
    add_cropped(p,"Resting lips",clipped(face,lipmask),(ox,oy),-12,9,5)
    repair(clean,lipmask,3)
    face[:] = clean
    if speaking is None:
        mouth_paint(p)
    else:
        # This registered shape encloses the new lip ink, tongue and upper teeth,
        # not the cheek or chin surrounding the generated keyframe.
        aperture = contour((464,549),(484,537,529,530,560,542),(565,555,552,579,519,584),
                           (493,585,474,571,466,559),(464,554,463,551,464,549))
        aperture = aperture * (468 / 1024)
        oral = clipped(speaking, cv2.GaussianBlur(mask(speaking.shape, aperture), (3,3), .55))
        add_cropped(p, "Mouth cavity and tongue", oral, (590,180), -13, 10, 7)
    if closed_eyes is not None:
        for side, box in (("L", (691,316,808,402)), ("R", (830,300,948,388))):
            left, top, right, bottom = box
            patch = closed_eyes[top-180:bottom-180, left-590:right-590].copy()
            # Feather into the untouched skin/hair outside the edited keyframe.
            height, width = patch.shape[:2]
            yy, xx = np.indices((height, width))
            edge = np.minimum.reduce((xx, yy, width-1-xx, height-1-yy))
            alpha = np.clip(edge / 10, 0, 1)
            patch[..., 3] = np.rint(patch[..., 3] * (alpha * alpha * (3-2*alpha))).astype(np.uint8)
            add_cropped(p, "Closed eyelid " + side, patch, (left,top), -21, 11, 8)


def mouth_paint(p):
    # Three-tone cel shading; draw large for antialiasing, then downsample.
    canvas=np.zeros((110,180,4),np.uint8)
    def paint(path,colour):
        a=mask(canvas.shape,path)
        canvas[a>0,:3]=colour
        canvas[...,3]=np.maximum(canvas[...,3],a)
    paint(contour((11,28),(51,32,111,31,160,18),(151,53,134,81,89,83),(61,82,29,63,11,28)),[133,68,76])
    paint(contour((21,32),(51,36,121,33,153,23),(147,34,140,39,127,41),(84,44,46,46,21,32)),[255,240,226])
    paint(contour((49,65),(73,48,104,48,127,61),(111,78,81,87,49,65)),[230,146,149])
    rgba=np.asarray(Image.fromarray(canvas).resize((52,32),Image.Resampling.LANCZOS))
    add_cropped(p,"Mouth cavity and tongue",rgba,(798,424),-13,10,7)


def forearm(p, base, rear_hair=None):
    # The left elbow emerges under the existing black ruffle. Art trace in half-scale.
    path=contour((219,451),(239,448,268,455,302,476),(299,512,282,557,268,609),
        (260,632,239,640,211,641),(204,645),(208,676),(196,686),(169,677),
        (163,693,154,708,145,726),(143,732),(137,730),(139,712),(134,720),(133,741),(128,753),
        (124,751),(122,744),(116,752),(111,750),(109,746),(107,736),(103,741),(98,740),
        (110,715,120,694,137,681),(146,671),(131,652),(132,642),(153,636),(167,625),
        (156,610,152,592,154,582),(164,565,193,536,201,512),(210,493,219,463,219,451))
    alpha=mask(base.shape,path*2)
    # Refine the cut against the artist's ink. Cloth/skin and back hair
    # are strongly distinguished in colour, including between the fingers.
    kernel = np.ones((35,35),np.uint8)
    area = cv2.dilate(alpha,kernel)
    core = cv2.erode(alpha,kernel)
    gc=np.where(area>0,cv2.GC_PR_BGD,cv2.GC_BGD).astype(np.uint8)
    gc[alpha>130]=cv2.GC_PR_FGD
    gc[(core>0)&(base[...,:3].max(2)>110)]=cv2.GC_FGD
    gc[base[...,3]<10]=cv2.GC_BGD
    x0,y0,w0,h0=cv2.boundingRect(area)
    sl=np.s_[y0-3:y0+h0+3,x0-3:x0+w0+3]
    crop=np.ascontiguousarray(gc[sl])
    cv2.setRNGSeed(37)
    cv2.grabCut(np.ascontiguousarray(base[sl][...,:3]),crop,None,np.zeros((1,65)),np.zeros((1,65)),4,cv2.GC_INIT_WITH_MASK)
    gc[sl]=crop
    alpha=np.where((gc==1)|(gc==3),255,0).astype(np.uint8)
    # Restore the ink-black bracelet; it shares the background hair palette.
    band=mask(base.shape, contour((161,630),(168,616),(176,618,201,622,206,631),
              (214,634,213,645,208,647),(202,643),(184,635,170,631,161,630))*2)
    alpha=np.maximum(alpha,band)
    # Detached highlight islands belong to the rear hair, not to the hand.
    _,labels,stats,_=cv2.connectedComponentsWithStats(alpha)
    largest=1+np.argmax(stats[1:,cv2.CC_STAT_AREA])
    alpha=np.where(labels==largest,alpha,0).astype(np.uint8)
    # Isolate bare fingers from the fine, dark rear strand touching their tips.
    rgb=base[...,:3].astype(np.int16)
    skin=((rgb[...,0]-rgb[...,1]>5)&(rgb[...,1]-rgb[...,2]>0)&(rgb[...,0]>115)).astype(np.uint8)
    near_skin=cv2.dilate(skin,np.ones((9,9),np.uint8))
    alpha[(np.indices(alpha.shape)[0]>1366)&(near_skin==0)]=0
    alpha=cv2.GaussianBlur(alpha,(3,3),.6)
    # Moving limb is in front of long blue-black back hair. Paint what the plate
    # cannot show: a fan of tapered shadow strands between cuff, skirt and elbow.
    limb=clipped(base,alpha)
    # The three-view sheet uses paper white inside this lace cuff. Restore
    # the sleeve lining on its own layer surface so the wrist joins the hand.
    lace=mask(base.shape,contour((156,654),(161,649,172,637,178,636),(183,632,183,638,182,644),
               (181,652,181,661,179,665),(173,660,165,658,156,654))*2)
    lining=(lace>0)&(limb[...,3]<180)
    limb[lining]=[201,181,186,255]
    add_cropped(p,"Teaching forearm",limb,(0,0),-7,13,21)

    # Build the newly revealed hair as overlapping tapered cel-shaded locks.
    # Unlike diffusion/inpainting, each stroke runs from root to an actual tip.
    rear=np.zeros_like(base)
    def ribbon(start, middle1, middle2, tip, width, palette):
        t=np.linspace(0,1,150)[:,None]
        a,b,c,d=map(lambda xy:np.array(xy,float),[start,middle1,middle2,tip])
        spine=(1-t)**3*a+3*(1-t)**2*t*b+3*(1-t)*t*t*c+t**3*d
        tangent=np.gradient(spine,axis=0)
        normal=np.c_[-tangent[:,1],tangent[:,0]]
        normal/=np.linalg.norm(normal,axis=1)[:,None]
        radius=width*(.72+.35*np.sin(t*np.pi))*(1-t**2.1)
        for lo,hi,color in [(-1,1,palette[0]),(-.91,.81,palette[1]),(-.58,.48,palette[2]),(-.38,-.13,palette[3])]:
            trace=np.vstack([spine+normal*radius*lo,(spine+normal*radius*hi)[::-1]])*2
            a=mask(base.shape,trace)
            rear[a>0,:3]=color
            rear[...,3]=np.maximum(rear[...,3],a)
    ink=(26,27,43);blue=(40,48,70);steel=(48,59,85);light=(55,65,92)
    ribbon((279,431),(250,528),(103,689),(158,781),27,[ink,blue,steel,light])
    ribbon((257,441),(207,563),(97,687),(133,760),21,[ink,blue,(45,53,76),steel])
    ribbon((294,435),(258,549),(161,651),(173,763),36,[ink,(39,46,66),(46,53,76),steel])
    ribbon((308,447),(290,527),(194,679),(142,750),20,[ink,blue,steel,light])
    ribbon((245,425),(229,515),(152,593),(111,695),10,[ink,(37,40,54),(50,52,68),(61,61,78)])
    # Remove all traces of the hidden hand within the original outline. Let
    # adjacent original silhouette/cloth win outside it, preserving the skirt.
    hidden=cv2.dilate(mask(base.shape,path*2),np.ones((9,9),np.uint8))>0
    hidden |= alpha>4
    if rear_hair is not None:
        # Keep the traced silhouette and original foreground. The registered
        # repair supplies colour only where hair is revealed by the cut sleeve.
        usable = hidden & (rear[..., 3] > 25) & (rear_hair[..., 3] > 200) & (rear_hair[..., :3].max(axis=2) < 145)
        mix = cv2.GaussianBlur(usable.astype(np.float32), (13,13), 3) * usable
        rear[..., :3] = np.rint(rear[..., :3] * (1 - mix[..., None]) + rear_hair[..., :3] * mix[..., None]).astype(np.uint8)
    base[hidden]=rear[hidden]



def assemble(p, image, rear_hair=None, closed_eyes=None, speaking=None):
    base=np.asarray(image).copy()
    face_parts(p,base,closed_eyes,speaking)
    forearm(p,base,rear_hair)
    split_accessories(p,base)
    p.part("Hair, head, bodice and skirt",Image.fromarray(base),0,0,2,35,48)
