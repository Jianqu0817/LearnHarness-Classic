import assert from 'node:assert/strict';
import { test } from 'node:test';
import { classroomGaze, closeupView, LangCoreClassroomDriver, teachingExpression } from '../src/theme/langcoreAvatar.ts';

const rest = { expression: 'neutral', pointing: false, x: 0, y: 0, mouth: 0, speaking: false };

test('the camera keeps ears and torso clear of the edges and the expanded dialogue', () => {
  for (const [width, height, available] of [[356,720,556], [220,620,278], [560,900,412]]) {
    const rect = { top: 65, left: 550, width, height };
    for (const pullback of [0, 1]) {
      const camera = closeupView(width, height, available, pullback);
      const scale = camera.zoom * Math.min(width / 1728, height / 2304);
      const origin = height * (1 - camera.panY) / 2 - scale * 1152;
      assert.ok(origin >= 0 && origin + scale * 900 < available);
      assert.ok(402 * scale < width / 2);
      const eyeY = rect.top + origin + 306 * scale;
      const gaze = classroomGaze(rect.left + width / 2, eyeY, rect, camera);
      assert.ok(Math.abs(gaze.y) < 1e-6 && gaze.x === 0);
      const board = classroomGaze(220, eyeY + 100, rect, camera);
      assert.ok(board.x < 0 && board.y < 0);
    }
  }
});

test('teaching gestures open and relax the sleeves, with more room for pointing', () => {
  const driver = new LangCoreClassroomDriver();
  const advance = (cue, count) => {
    let frame;
    for (let i = 0; i < count; i++) frame = driver.step(1/60, { ...rest, ...cue }, false);
    return { ...frame };
  };
  const idle = advance({}, 120);
  const explain = advance({beat: 1}, 25);
  const relaxed = advance({beat: 1}, 180);
  assert.ok(explain.ParamArmR > idle.ParamArmR + 0.9);
  assert.ok(relaxed.ParamArmR < -0.5);
  const ask = advance({beat: 2, question: true}, 25);
  assert.ok(ask.ParamArmL > 0 && ask.ParamAngleZ < -3);
  const point = advance({beat: 3, pointing: true}, 90);
  assert.ok(point.ParamArmR > 0.6 && driver.pullback > 0.95);
  const listen = advance({beat: 4, expression: 'listening'}, 25);
  assert.ok(listen.ParamAngleY < -6 && listen.ParamArmR < 0);
});

test('pointing preserves a smile and both eyes reopen after the brief reaction', () => {
  const driver = new LangCoreClassroomDriver();
  const expression = teachingExpression('encouraging', 'point');
  assert.equal(expression, 'encouraging');
  assert.equal(teachingExpression('neutral', 'point'), 'point_board');
  assert.equal(teachingExpression('thoughtful', 'idle'), 'thinking');
  const cue = { ...rest, expression, pointing: true };
  let blink = false;
  for (let i = 0; i < 150; i++) {
    const frame = driver.step(1/60, cue, false);
    if (frame.ParamEyeLOpen < 0.1 && frame.ParamEyeROpen < 0.1) blink = true;
    if (i > 60) {
      assert.ok(frame.ParamEyeLOpen > 0.8 && frame.ParamEyeROpen > 0.8);
      assert.ok(frame.ParamMouthForm > 0.8 && frame.ParamArmR > 0.6);
    }
  }
  assert.ok(blink);
});

test('silent speech releases the mouth, audio controls it independently, and reduced motion stays still', () => {
  const driver = new LangCoreClassroomDriver();
  const speak = { ...rest, speaking: true };
  const levels = Array.from({length: 60}, () => driver.step(1/60, speak, false).ParamMouthOpenY);
  assert.ok(Math.max(...levels) > 0.2 && Math.min(...levels) < 0.08);
  for (let i = 0; i < 30; i++) driver.step(1/60, rest, false);
  assert.ok(driver.step(1/60, rest, false).ParamMouthOpenY < 0.001);
  for (let i = 0; i < 15; i++) driver.step(1/60, { ...rest, mouth: 0.9 }, false);
  assert.ok(driver.step(1/60, { ...rest, mouth: 0.9 }, false).ParamMouthOpenY > 0.7);
  const still = { ...driver.step(1/60, { ...speak, x: 1 }, true) };
  assert.equal(still.ParamMouthOpenY, 0);
  assert.deepEqual(driver.step(0.05, { ...rest, x: -1 }, true), still);
});
