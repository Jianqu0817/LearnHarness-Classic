export type ParameterRole = 'mouth' | 'blink' | 'blinkLeft' | 'blinkRight' | 'look' | 'lookX'
  | 'lookY' | 'head' | 'breath' | 'point';
type Vector = [number, number];
export type ParameterValue = number | Vector;
export type Inochi2DPackage = {
  model: string;
  parameters?: Partial<Record<ParameterRole, string>>;
  camera?: { x?: number; y?: number; scale?: number };
  expressions?: Record<string, Record<string, ParameterValue>>;
};

type Parameter = {
  name: string;
  is_vec2: boolean;
  min: Vector;
  max: Vector;
  defaults: Vector;
};
type Node = {
  enabled?: boolean;
  opacity?: number;
  lockToRoot?: boolean;
  transform?: { trans?: number[]; rot?: number[]; scale?: number[] };
  mesh?: { verts?: number[]; origin?: number[] };
  children?: Node[];
};
type Puppet = { param?: Parameter[]; nodes: Node };
type Matrix = [number, number, number, number, number, number];
export type ModelBounds = { left: number; top: number; right: number; bottom: number };

export function resolveInochiModel(directory: string, path: string) {
  const base = new URL(directory, location.origin);
  const url = new URL(path, base);
  // Only the installation can supply code; persona packages are local puppet data.
  if (!/\.(inp|inx)$/i.test(url.pathname) || url.origin !== base.origin || !url.pathname.startsWith(base.pathname)
    || /[\\?#]|%2f|%5c/i.test(path) || url.search || url.hash) {
    throw new Error('Inochi2D model escapes its character package or is not an INP/INX file.');
  }
  return url.href;
}

export function readInochiPuppet(bytes: Uint8Array): Puppet {
  const decoder = new TextDecoder();
  if (bytes.byteLength < 12 || decoder.decode(bytes.subarray(0, 8)) !== 'TRNSRTS\0') {
    throw new Error('The installed Inochi2D renderer requires an INP1 model.');
  }
  const size = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength).getUint32(8);
  if (size > bytes.byteLength - 12) throw new Error('Truncated Inochi2D puppet.');
  return JSON.parse(decoder.decode(bytes.subarray(12, 12 + size))) as Puppet;
}

// Seed the alpha-bounds scan from neutral mesh vertices. Transparent padding,
// masks and expression visibility are resolved by the actual renderer, not this estimate.
export function approximateModelBounds(root: Node): ModelBounds {
  const bounds = { left: Infinity, top: Infinity, right: -Infinity, bottom: -Infinity };
  const identity: Matrix = [1, 0, 0, 1, 0, 0];
  function visit(node: Node, [a, b, c, d, x, y]: Matrix, rootMatrix?: Matrix) {
    if (node.enabled === false || node.opacity === 0) return;
    const { trans = [0, 0], rot = [0, 0, 0], scale = [1, 1] } = node.transform ?? {};
    const cosine = Math.cos(rot[2]);
    const sine = Math.sin(rot[2]);
    const matrix: Matrix = [
      (a * cosine + c * sine) * scale[0], (b * cosine + d * sine) * scale[0],
      (c * cosine - a * sine) * scale[1], (d * cosine - b * sine) * scale[1],
      a * trans[0] + c * trans[1] + x, b * trans[0] + d * trans[1] + y,
    ];
    const { verts = [], origin = [0, 0] } = node.mesh ?? {};
    for (let index = 0; index + 1 < verts.length; index += 2) {
      const localX = verts[index] - origin[0];
      const localY = verts[index + 1] - origin[1];
      const modelX = matrix[0] * localX + matrix[2] * localY + matrix[4];
      const modelY = matrix[1] * localX + matrix[3] * localY + matrix[5];
      bounds.left = Math.min(bounds.left, modelX);
      bounds.right = Math.max(bounds.right, modelX);
      bounds.top = Math.min(bounds.top, modelY);
      bounds.bottom = Math.max(bounds.bottom, modelY);
    }
    const rootTransform = rootMatrix ?? matrix;
    for (const child of node.children ?? []) visit(child, child.lockToRoot ? rootTransform : matrix, rootTransform);
  }
  visit(root, identity);
  if (!Number.isFinite(bounds.left) || bounds.right <= bounds.left || bounds.bottom <= bounds.top) {
    throw new Error('Inochi2D puppet has no visible mesh bounds.');
  }
  return bounds;
}

export function cameraFor(bounds: ModelBounds, width: number, height: number, hint: Inochi2DPackage['camera']) {
  const scale = Math.min(width / (bounds.right - bounds.left), height / (bounds.bottom - bounds.top))
    * (hint?.scale ?? 0.94);
  return {
    x: -(bounds.left + bounds.right) / 2 + (hint?.x ?? 0),
    // Align with the bottom of the cast slot, matching the existing sprite placement.
    y: height * 0.48 / scale - bounds.bottom + (hint?.y ?? 0),
    scale,
  };
}

const defaults: Record<ParameterRole, string[]> = {
  mouth: ['Mouth Open', 'Mouth:: Open', 'Mouth:: Shape'],
  blink: ['Eye Open', 'Blink'],
  blinkLeft: ['Eye:: Left:: Blink'],
  blinkRight: ['Eye:: Right:: Blink'],
  look: ['Eye Gaze 2D'],
  lookX: ['Eye Gaze X'],
  lookY: ['Eye Gaze Y'],
  head: ['Head Yaw', 'Head:: Yaw-Pitch'],
  breath: ['Breath'],
  point: ['Point'],
};

export function bindInochiParameters(puppet: Puppet, config: Inochi2DPackage) {
  const byName = new Map((puppet.param ?? []).map(parameter => [parameter.name, parameter]));
  const roles = Object.keys(defaults) as ParameterRole[];
  const bindings = new Map(roles.map(role => [role, byName.get(config.parameters?.[role] ??
    defaults[role].find(name => byName.has(name)) ?? '')]));
  return { byName, bindings };
}

export function driveInochiParameters(
  { byName, bindings }: ReturnType<typeof bindInochiParameters>,
  expression: Record<string, ParameterValue> | undefined,
  motion: { mouth: number; blink: number; lookX: number; lookY: number; breath: number; point: number },
) {
  const valueFor = (parameter: Parameter, axis: number, amount: number, base: number) => {
    const limit = (amount < 0 ? parameter.min : parameter.max)[axis];
    return base + Math.abs(amount) * (limit - base);
  };
  const values = new Map<Parameter, Vector>();
  for (const [name, value] of Object.entries(expression ?? {})) {
    const parameter = byName.get(name);
    if (parameter) values.set(parameter, Array.isArray(value) ? [...value] : [value, parameter.defaults[1]]);
  }
  const set = (role: ParameterRole, amount: number, second?: number) => {
    const parameter = bindings.get(role);
    if (!parameter) return;
    const [x, y] = values.get(parameter) ?? parameter.defaults;
    if (role === 'mouth' && parameter.is_vec2) {
      // Inochi mouth shapes use Y for opening and X for authored shape.
      const rest = values.get(parameter)?.[1] ?? parameter.min[1];
      values.set(parameter, [x, valueFor(parameter, 1, amount, rest)]);
    } else if (role.startsWith('blink')) {
      const closesToward = parameter.defaults[0] > (parameter.min[0] + parameter.max[0]) / 2 ? -amount : amount;
      values.set(parameter, [valueFor(parameter, 0, closesToward, x), y]);
    } else {
      values.set(parameter, [valueFor(parameter, 0, amount, x),
        parameter.is_vec2 && second !== undefined ? valueFor(parameter, 1, second, y) : y]);
    }
  };
  set('mouth', motion.mouth);
  set('blink', motion.blink);
  set('blinkLeft', motion.blink);
  set('blinkRight', motion.blink);
  set('look', motion.lookX, motion.lookY);
  set('lookX', motion.lookX);
  set('lookY', motion.lookY);
  set('head', motion.lookX * 0.6, motion.lookY * 0.38);
  set('breath', motion.breath * (1 - motion.point));
  set('point', motion.point);
  for (const [parameter, value] of values) {
    value[0] = Math.min(parameter.max[0], Math.max(parameter.min[0], value[0]));
    value[1] = Math.min(parameter.max[1], Math.max(parameter.min[1], value[1]));
  }
  return values;
}
