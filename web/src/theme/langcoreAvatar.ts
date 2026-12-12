import { resolveModelAsset } from './live2dBridge.ts';
import { parseRigManifest } from './langcore-upstream/characters/parseRig.ts';
import type { CharacterId, CharacterRenderConfig } from './langcore-upstream/characters/types';
import { createDefaultParams, type ParamId, type ParamValues, type PhysicsConfig, type RenderOptions } from './langcore-upstream/types/live2d.ts';

export type LangCorePackage = { rig: string; pack: string };

export async function loadLangCoreAvatar(directory: string, model: LangCorePackage, signal: AbortSignal) {
  const read = async (url: string) => {
    const response = await fetch(url, { signal, redirect: 'error' });
    if (!response.ok) throw new Error(`LangCore resource unavailable: ${url}`);
    return response.json();
  };
  const rigUrl = resolveModelAsset(directory, model.rig);
  const [raw, pack] = await Promise.all([
    read(rigUrl), read(resolveModelAsset(directory, model.pack)) as Promise<{ id: CharacterId; render: CharacterRenderConfig }>,
  ]);
  const rig = parseRigManifest(raw, pack.id, { maxParts: 128, maxCanvasDim: 4096 });
  for (const part of rig.parts) part.src = resolveModelAsset(directory, part.src, rigUrl);
  return { rig, render: pack.render };
}

// Full standing shot for the workshop, lobby and wide camera.
export const LANGCORE_VIEW: RenderOptions = {
  showMeshWireframe: false, showPivots: false, showBounds: false,
  backgroundStyle: 'transparent', zoom: 0.88, panX: 0, panY: -0.06,
};
// Nemuri's ears span x=523..1203 at rest. Reserve 60px on each side for turning
// around the neck, and fit the entire jacket (bottom y=876) above the dialogue.
export function closeupView(width: number, height: number, availableHeight: number, pullback = 0): RenderOptions {
  const scale = Math.min((width - 12) / 804, availableHeight / 950) * (1 - pullback * 0.10);
  const fitted = Math.min(width / 1728, height / 2304);
  const top = Math.max(12 * scale, Math.min(availableHeight * 0.13, (availableHeight - scale * 1040) * 0.32));
  return { ...LANGCORE_VIEW, zoom: scale / fitted, panY: 1 - (scale * 2304 + 2 * top) / height };
}

export function classroomGaze(x: number, y: number, rect: DOMRect, camera: RenderOptions) {
  const modelHeight = Math.min(rect.height, rect.width / 0.75) * camera.zoom;
  const eyeY = rect.top + rect.height * (1 - camera.panY) / 2 + (306 / 2304 - 0.5) * modelHeight;
  return {
    x: Math.tanh((x - rect.left - rect.width / 2) / rect.width),
    y: Math.tanh((eyeY - y) / (0.65 * rect.height)),
  };
}

export const LANGCORE_PHYSICS: PhysicsConfig = {
  enabled: true, hairStiffness: 1, hairDamping: 0.72, eyeJellyIntensity: 1.15,
  clothIntensity: 1.15, earBounce: 1.1, bustIntensity: 1, bustSoftness: 1,
  breathEnabled: true, breathSpeed: 1, breathAmp: 1, autoBlink: true,
  blinkInterval: 3.4, ledPulse: true,
};

const neutral = createDefaultParams();
// Sustained teaching expressions, not one-shot winks or open-mouthed reactions.
const expressions = {
  neutral,
  listening: { ...neutral, ParamEyeLOpen: 1.04, ParamEyeROpen: 1.04, ParamAngleY: -2,
    ParamAngleZ: 3.5, ParamBrowLY: 0.17, ParamBrowRY: 0.24, ParamMouthForm: 0.54 },
  explaining: { ...neutral, ParamBrowLY: 0.23, ParamBrowRY: 0.08, ParamAngleZ: -1.5, ParamMouthForm: 0.4 },
  focused: { ...neutral, ParamEyeLOpen: 0.89, ParamEyeROpen: 0.89, ParamBrowLY: -0.18, ParamBrowRY: -0.18,
    ParamBrowLAngle: -0.28, ParamBrowRAngle: -0.28, ParamMouthForm: -0.06, ParamAngleY: -3 },
  thinking: { ...neutral, ParamEyeLOpen: 0.85, ParamEyeROpen: 0.88, ParamBrowLY: 0.34,
    ParamBrowRY: -0.08, ParamMouthForm: 0, ParamAngleZ: 5, ParamAngleY: -4, ParamMouthX: 0.14 },
  curious: { ...neutral, ParamEyeLOpen: 1.14, ParamEyeROpen: 1.12, ParamBrowLY: 0.58, ParamBrowRY: 0.38,
    ParamMouthForm: 0.24, ParamAngleZ: -6, ParamAngleY: 3 },
  encouraging: { ...neutral, ParamEyeLOpen: 0.92, ParamEyeROpen: 0.92, ParamEyeLSmile: 0.74, ParamEyeRSmile: 0.74,
    ParamBrowLY: 0.28, ParamBrowRY: 0.28, ParamMouthForm: 0.95, ParamCheek: 0.42, ParamAngleZ: 3 },
  empathetic: { ...neutral, ParamEyeLOpen: 0.92, ParamEyeROpen: 0.92, ParamEyeLSmile: 0.25, ParamEyeRSmile: 0.25,
    ParamBrowLAngle: 0.46, ParamBrowRAngle: 0.46, ParamMouthForm: 0.32, ParamAngleZ: 4, ParamAngleY: -3 },
  point_board: { ...neutral, ParamBrowLY: 0.27, ParamBrowRY: 0.22, ParamAngleX: -6, ParamMouthForm: 0.16 },
};
export type TeachingExpression = keyof typeof expressions;
const aliases: Record<string, TeachingExpression> = {
  warm: 'encouraging', happy: 'encouraging', smile: 'encouraging', concerned: 'empathetic',
  thoughtful: 'thinking', think: 'thinking', explain: 'explaining', point: 'point_board',
};
export function teachingExpression(emotion: string, pose: string): TeachingExpression {
  for (const key of [emotion, pose]) {
    if (key === 'neutral') continue;
    if (Object.hasOwn(expressions, key)) return key as TeachingExpression;
    if (Object.hasOwn(aliases, key)) return aliases[key];
  }
  return 'neutral';
}

// Values are relative to the face cue. Arms rotate about the shoulders, not the elbows.
const gestures = {
  rest:    { left: -0.78, right: -0.68, turn: -3, tilt: -2, lean: -0.6, pullback: 0 },
  explain: { left: -0.66, right: -0.15, turn: -6, tilt: -1, lean: -1.0, pullback: 0.5 },
  ask:     { left: -0.38, right: -0.86, turn:  2, tilt: -1, lean: -0.7, pullback: 0.2 },
  ponder:  { left: -0.95, right: -0.84, turn:  6, tilt:  1, lean:  0.6, pullback: 0 },
  listen:  { left: -0.85, right: -0.92, turn: -1, tilt:  1, lean: -1.0, pullback: 0 },
  praise:  { left: -0.32, right: -0.3,  turn:  2, tilt:  0, lean:  0.4, pullback: 0.65 },
  point:   { left: -0.76, right:  0.72, turn: -7, tilt: -2, lean: -1.6, pullback: 1 },
};
type Gesture = keyof typeof gestures;

function gestureFor(input: LangCoreInput): Gesture {
  if (input.expression === 'listening') return 'listen';
  if (input.pointing) return 'point';
  switch (input.expression) {
    case 'encouraging': return 'praise';
    case 'curious': return 'ask';
    case 'thinking': return 'ponder';
    case 'empathetic': return 'listen';
    case 'explaining': case 'focused': return 'explain';
    default: return input.question ? 'ask' : input.beat !== undefined ? 'explain' : 'rest';
  }
}

function pulse(time: number, start: number, duration: number) {
  if (time <= start || time >= start + duration) return 0;
  return Math.sin(Math.PI * (time - start) / duration) ** 2;
}

const ids = Object.keys(neutral) as ParamId[];
export type LangCoreInput = {
  expression: TeachingExpression; pointing: boolean; beat?: number; question?: boolean; x: number; y: number; mouth: number; speaking: boolean;
};

export class LangCoreClassroomDriver {
  private readonly expression = createDefaultParams();
  private readonly frame = createDefaultParams();
  private x = 0;
  private y = 0;
  private gazeX = 0;
  private gazeY = 0;
  private readonly pose = { ...gestures.rest };
  private lastGesture: Gesture = 'rest';
  private lastBeat?: number;
  private gestureTime = 0;
  private cameraDistance = 0;

  private mouth = 0;
  private time = 0;
  private speakingTime = 0;
  private lastExpression: TeachingExpression = 'neutral';
  private reactionTime = 1;

  get pullback() { return this.cameraDistance; }

  step(dt: number, input: LangCoreInput, reducedMotion: boolean): ParamValues {
    const target = expressions[input.expression];
    const gesture = gestureFor(input);
    const posture = gestures[gesture];
    if (reducedMotion) {
      Object.assign(this.expression, target);
      this.x = this.y = this.gazeX = this.gazeY = this.mouth = this.speakingTime = 0;
      this.reactionTime = 1;
      this.lastExpression = input.expression;
      this.cameraDistance = 0;
      this.lastGesture = gesture;
      this.lastBeat = input.beat;
      this.gestureTime = 3;
      Object.assign(this.pose, posture);
      return Object.assign(this.frame, target, { ParamArmL: posture.left, ParamArmR: posture.right });
    }

    const approach = (rate: number) => 1 - Math.exp(-rate * dt);
    this.time += dt;
    if (this.lastExpression !== input.expression) {
      this.lastExpression = input.expression;
      this.reactionTime = 0;
    }
    this.reactionTime += dt;
    const blend = approach(8);
    for (const key of ids) this.expression[key] += (target[key] - this.expression[key]) * blend;

    // Eyes lead, then head, then shoulders. Avoid a permanent hard stare at a parked mouse.
    const t = this.time;
    const glance = input.expression === 'thinking' ? 0.28 : 0.05 * Math.sin(t * 1.07);
    this.gazeX += (input.x - this.gazeX) * approach(16);
    this.gazeY += (input.y - this.gazeY) * approach(16);
    this.x += (this.gazeX - this.x) * approach(5);
    this.y += (this.gazeY - this.y) * approach(5);
    if (gesture !== this.lastGesture || input.beat !== this.lastBeat) {
      this.lastGesture = gesture;
      this.lastBeat = input.beat;
      this.gestureTime = 0;
    }
    this.gestureTime += dt;
    const age = this.gestureTime;
    const accent = pulse(age, 0, 0.85);
    const reply = pulse(age, 0.55, 0.65);
    // After delivering a line, relax the shoulders while maintaining eye contact.
    const settle = gesture === 'explain' && !input.speaking && !input.mouth && age > 2.4;
    const stance = settle ? gestures.rest : posture;
    const follow = approach(5);
    const pose = this.pose;
    pose.left += (stance.left - pose.left) * follow;
    pose.right += (stance.right - pose.right) * follow;
    pose.turn += (stance.turn - pose.turn) * follow;
    pose.tilt += (stance.tilt - pose.tilt) * follow;
    pose.lean += (stance.lean - pose.lean) * follow;
    this.cameraDistance += (stance.pullback - this.cameraDistance) * approach(3.5);

    // Silent typewriter playback has its own restrained articulation. Voice uses the measured envelope.
    this.speakingTime = input.speaking ? this.speakingTime + dt : 0;
    const phase = this.speakingTime * 30;
    const silentSpeech = 0.34 * Math.abs(Math.sin(phase / 2)) * (0.82 + 0.18 * Math.cos(phase * 0.32));
    const opening = input.speaking ? silentSpeech : input.mouth * 0.85;
    this.mouth += (opening - this.mouth) * approach(opening > this.mouth ? 30 : 18);

    const { x, y, mouth, frame } = this;
    const reaction = Math.sin(Math.PI * Math.min(1, this.reactionTime / 0.58));
    let emphasis = 3 * accent;
    if (gesture === 'praise' || gesture === 'listen') emphasis = -10 * accent - 5 * reply;
    else if (gesture === 'ask') emphasis = 6 * accent;
    else if (gesture === 'ponder') emphasis = -7 * accent;
    const glanceAway = gesture === 'ponder' ? pulse(age, 0, 1.65) : 0;
    const shift = Math.sin(t * 0.83) + 0.45 * Math.sin(t * 1.72);
    Object.assign(frame, this.expression);
    frame.ParamAngleX += x * 12 + pose.turn + 2 * shift + glanceAway * 7;
    frame.ParamAngleY += y * 10 + 1.6 * Math.sin(t * 1.62) + emphasis;
    frame.ParamAngleZ += pose.tilt - x * 2 + 1.4 * shift + (gesture === 'ask' ? -4 * accent : 0);
    frame.ParamBodyAngleX += x * 4 + pose.turn * 0.65 + shift;
    frame.ParamBodyAngleY += y * 2 + emphasis * 0.43;
    frame.ParamBodyAngleZ += pose.lean + 0.65 * Math.sin(t * 0.72 - 0.3) - x * 0.6;
    frame.ParamEyeBallX = this.gazeX * 0.65 + glance;
    frame.ParamEyeBallY = this.gazeY * 0.68 + 0.04 * Math.sin(t * 1.72) + glanceAway * 0.28;
    frame.ParamBrowLY += reaction * 0.17 + mouth * 0.14 + (gesture === 'ask' ? 0.15 * accent : 0);
    frame.ParamBrowRY += reaction * 0.14 + mouth * 0.12;
    const openArms = gesture === 'praise' ? 0.82 * accent : 0;
    frame.ParamArmL = pose.left + openArms + (gesture === 'ask' ? 0.68 * accent : 0) + 0.04 * shift;
    frame.ParamArmR = pose.right + openArms + (gesture === 'explain' ? 0.75 * accent - 0.28 * reply :
      gesture === 'point' ? 0.24 * accent : 0.05 * Math.sin(t * 1.46));
    if (input.expression === 'encouraging') {
      // A brief smiling blink, then both eyes reopen even if the cue lasts a whole turn.
      const smile = Math.max(0, (reaction - 0.58) / 0.42);
      frame.ParamEyeLOpen *= 1 - smile;
      frame.ParamEyeROpen *= 1 - smile;
    }
    frame.ParamMouthOpenY = mouth;
    frame.ParamMouthFunnel = mouth * (0.33 + 0.28 * Math.sin(t * 13));
    return frame;
  }
}
