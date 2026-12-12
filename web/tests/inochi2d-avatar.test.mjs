import assert from 'node:assert/strict';
import { test } from 'node:test';
import { approximateModelBounds, bindInochiParameters, cameraFor, driveInochiParameters, readInochiPuppet } from '../src/theme/inochi2dModel.ts';

const parameter = (name, defaults = [0, 0], min = [0, 0], max = [1, 0], is_vec2 = false) => ({ name, defaults, min, max, is_vec2 });

test('INP1 model parameters keep authored expressions and drive only available rig controls', () => {
  const bytes = Buffer.from(JSON.stringify({ param: [
    parameter('Open'), parameter('Eye Open', [1, 0]), parameter('Acclaim'),
    parameter('Eye Gaze 2D', [0, 0], [-1, -1], [1, 1], true),
  ], nodes: {} }));
  const size = Buffer.alloc(4);
  size.writeUInt32BE(bytes.length);
  const puppet = readInochiPuppet(Buffer.concat([Buffer.from('TRNSRTS\0'), size, bytes]));
  const bindings = bindInochiParameters(puppet, { model: 'test.inp', parameters: { mouth: 'Open', breath: 'Unused' } });
  const values = driveInochiParameters(bindings, { Acclaim: 0.8, Open: 0.2, Missing: 5 },
    { mouth: 0.5, blink: 1, lookX: -0.25, lookY: 0.5, breath: 1, point: 0 });

  const given = Object.fromEntries([...values].map(([p, value]) => [p.name, value.map(axis => Number(axis.toFixed(3)))]));
  assert.deepEqual(given, {
    Acclaim: [0.8, 0], Open: [0.6, 0], 'Eye Open': [0, 0], 'Eye Gaze 2D': [-0.25, 0.5],
  });
  assert.throws(() => readInochiPuppet(Buffer.from('TRNSRTS2bad!')), /requires an INP1/);
});

test('camera fits transformed puppet width and keeps the visible bottom aligned', () => {
  const box = approximateModelBounds({ transform: { trans: [10, 20, 0] }, children: [
    { mesh: { verts: [-50, -100, 50, -100, 50, 100, -50, 100] }, transform: { scale: [2, 2] } },
    { enabled: false, mesh: { verts: [-500, -500, 500, 500] } },
  ] });
  assert.deepEqual(box, { left: -90, top: -180, right: 110, bottom: 220 });
  const camera = cameraFor(box, 300, 350, undefined);
  assert.equal((box.left + box.right) / 2 + camera.x, 0);
  assert.equal(Math.round((box.bottom + camera.y) * camera.scale + 350 / 2), 343);
});
