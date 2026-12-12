"""Build the waist-up XiaoZ from the cleaned 2K Nano Banana portrait.

Usage: python tools/xiaoz_inp/flagship.py MASTER.png REFERENCE.png OUTPUT.inp
    [--rear-hair REGISTERED.png] [--portrait CLEAN_PORTRAIT.png]
    [--closed-eyes CLOSED.png] [--speaking OPEN.png]

MASTER is the 4:5 crop from reference coordinates x=45..1541, y=0..1870.
REFERENCE is the existing transparent 1596×2128 front plate. The optional
rear-hair repair is the 896×896 shoulder crop starting at (0, 768).
Both optional facial keys use the 468×468 face window at (590, 180).
"""
import argparse
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from art import assemble
from build import bind_motion
from writer import Puppet

REFERENCE_WIDTH, REFERENCE_HEIGHT = 1596, 2128
LEFT, TOP, RIGHT, BOTTOM = 45, 0, 1541, 1870
WAIST = 1756
FADE_START = 1727


def remove_matte_dust(image):
    """Drop detached flecks, retaining feathering attached to the silhouette."""
    pixels = np.asarray(image.convert("RGBA")).copy()
    alpha = pixels[..., 3]
    _, labels, shapes, _ = cv2.connectedComponentsWithStats((alpha >= 14).astype(np.uint8))
    if len(shapes) < 2:
        raise ValueError("The portrait has no opaque character")
    subject = labels == (1 + np.argmax(shapes[1:, cv2.CC_STAT_AREA]))
    shoulder = cv2.dilate(subject.astype(np.uint8), np.ones((3, 3), np.uint8))
    alpha[shoulder == 0] = 0
    pixels[alpha == 0, :3] = 0
    return Image.fromarray(pixels)


def match_landmarks(source, target, unchanged, minimum_matches):
    sift = cv2.SIFT_create()

    def features(pixels):
        grey = cv2.cvtColor(pixels, cv2.COLOR_RGBA2GRAY)
        solid = ((pixels[..., 3] >= 245) & unchanged).astype(np.uint8)
        return sift.detectAndCompute(grey, cv2.erode(solid, np.ones((7, 7), np.uint8)))

    source_points, source_desc = features(source)
    target_points, target_desc = features(target)
    pairs = cv2.BFMatcher().knnMatch(source_desc, target_desc, k=2)
    matches = [best for best, runner_up in pairs if best.distance < 0.72 * runner_up.distance]
    if len(matches) < minimum_matches:
        raise ValueError("Generated art has too few unchanged landmarks to register")
    src = np.float32([source_points[match.queryIdx].pt for match in matches])
    dst = np.float32([target_points[match.trainIdx].pt for match in matches])
    transform, inliers = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=2.3)
    if transform is None or int(inliers.sum()) < minimum_matches:
        raise ValueError("Generated art does not align with the reference; do not bind this candidate")
    inliers = inliers.ravel() != 0
    reprojection = src[inliers] @ transform[:, :2].T + transform[:, 2]
    error = np.linalg.norm(reprojection - dst[inliers], axis=1)
    print(f"{inliers.sum()} matching landmarks; median registration error {np.median(error):.2f}px; transform {transform.round(4).tolist()}")
    return transform


def match_portrait(master, reference):
    dimensions = (RIGHT - LEFT, BOTTOM - TOP)
    landmarks = np.asarray(reference.crop((LEFT, TOP, RIGHT, BOTTOM)))
    reduced = np.asarray(master.resize(dimensions, Image.Resampling.LANCZOS))
    transform = match_landmarks(reduced, landmarks, np.ones(landmarks.shape[:2], dtype=bool), 30)
    transform[:, 2] += [LEFT, TOP]
    return transform


def facial_key(path, reference, eye_edit):
    target = np.asarray(reference.crop((590,180,1058,648)))
    source = np.asarray(Image.open(path).convert("RGBA").resize((468,468), Image.Resampling.LANCZOS))
    unchanged = np.ones((468,468), dtype=bool)
    if eye_edit:
        unchanged[110:221, 95:375] = False
    else:
        unchanged[217:286, 183:276] = False
    print(f"Registering facial key {path.name}")
    transform = match_landmarks(source, target, unchanged, 24)
    return cv2.warpAffine(source, transform, (468,468), flags=cv2.INTER_CUBIC)


def registered_plates(master, reference):
    transform = match_portrait(master, reference)
    sx, sy = master.width / (RIGHT - LEFT), master.height / (BOTTOM - TOP)
    detail_scale = min(sx, sy)
    target_w, target_h = round(REFERENCE_WIDTH * detail_scale), round(WAIST * detail_scale)
    output = transform * detail_scale
    output[:, :2] /= [sx, sy]
    source = np.asarray(master).astype(np.float32)
    source[..., :3] *= source[..., 3:4] / 255
    rgba = cv2.warpAffine(source, output, (target_w, target_h), flags=cv2.INTER_CUBIC)
    np.clip(rgba, 0, 255, out=rgba)
    rgba[..., :3] = np.clip(rgba[..., :3] * 255 / np.maximum(rgba[..., 3:4], 1), 0, 255)
    rows = np.arange(target_h) / detail_scale
    hem = np.clip((WAIST - rows) / (WAIST - FADE_START), 0, 1)
    rgba[..., 3] *= (hem * hem * (3 - 2 * hem))[:, None]
    high = Image.fromarray(np.rint(rgba).astype(np.uint8))
    low = high.resize((REFERENCE_WIDTH, WAIST), Image.Resampling.LANCZOS)
    return low, high


def restore_texture_detail(puppet, low, high):
    """Recover source texels without reintroducing pixels edited during rigging.

    The working tracings remain in original coordinates. Add the difference
    between native 2K and working-resolution source only to original colours;
    hand-drawn interiors, eye masks and occlusion repairs keep their own paint.
    """
    source_low = np.asarray(low).astype(np.float32)
    source_high = np.asarray(high).astype(np.float32)
    scale_x = high.width / low.width
    scale_y = high.height / low.height
    for index, (name, (_, mesh)) in enumerate(puppet.geometry.items()):
        x, y = mesh[0].round().astype(int)
        tile = puppet.textures[index]
        width, height = tile.size
        size = (round(width * scale_x), round(height * scale_y))
        enlarged = np.asarray(tile.resize(size, Image.Resampling.LANCZOS)).astype(np.float32)
        canonical = source_low[y:y+height, x:x+width]
        current = np.asarray(tile).astype(np.float32)
        same_ink = np.abs(canonical[..., :3] - current[..., :3]).max(axis=2) <= 6
        support = same_ink & (canonical[..., 3] > 230) & (current[..., 3] > 230)
        weights = cv2.resize(support.astype(np.float32), size, interpolation=cv2.INTER_LINEAR)
        xx = ((np.arange(size[0])+.5)*width/size[0] + x)*scale_x-.5
        yy = ((np.arange(size[1])+.5)*height/size[1] + y)*scale_y-.5
        map_x, map_y = (grid.astype(np.float32) for grid in np.meshgrid(xx, yy))
        native = cv2.remap(source_high[..., :3], map_x, map_y, cv2.INTER_CUBIC)
        working = cv2.resize(canonical[..., :3], size, interpolation=cv2.INTER_CUBIC)
        enlarged[..., :3] += (native - working) * weights[..., None]
        # Resampling antialiased lace and hair can recreate subpixel flecks at
        # alpha ~1. Drop those, leaving intentional texture edges untouched.
        enlarged[enlarged[..., 3] <= 5] = 0
        puppet.textures[index] = Image.fromarray(np.rint(np.clip(enlarged, 0, 255)).astype(np.uint8))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("master", type=Path)
    parser.add_argument("reference", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--rear-hair", type=Path)
    parser.add_argument("--portrait", type=Path)
    parser.add_argument("--closed-eyes", type=Path)
    parser.add_argument("--speaking", type=Path)
    args = parser.parse_args()
    master = remove_matte_dust(Image.open(args.master))
    reference = Image.open(args.reference).convert("RGBA")
    if reference.size != (REFERENCE_WIDTH, REFERENCE_HEIGHT):
        parser.error("Use the original 1596×2128 transparent front plate as the registration reference")
    low, high = registered_plates(master, reference)
    rear = None
    if args.rear_hair:
        crop = Image.open(args.rear_hair).convert("RGBA")
        if crop.size != (896, 896):
            parser.error("The registered rear-hair crop must be 896×896")
        rear = np.zeros((low.height, low.width, 4), dtype=np.uint8)
        rear[768:1664, :896] = np.asarray(crop)

    closed_eyes = facial_key(args.closed_eyes, low, True) if args.closed_eyes else None
    speaking = facial_key(args.speaking, low, False) if args.speaking else None
    puppet = Puppet(*low.size)
    assemble(puppet, low, rear, closed_eyes, speaking)
    bind_motion(puppet, flagship=True)
    restore_texture_detail(puppet, low, high)
    puppet.pack_atlases()
    puppet.save(args.output)
    if args.portrait:
        margin = round(LEFT * high.width / low.width)
        high.crop((margin, 0, high.width - margin, high.height)).save(args.portrait)
    print(f"{len(puppet.parts)} native meshes, {len(puppet.params)} controls, atlases {[image.size for image in puppet.textures]}")


if __name__ == "__main__":
    main()
