import { useEffect, useRef } from 'react';
import { audioEngine } from '../multimodal/audioEngine';
import { subscribeStageFocus } from './live2dBridge';
import {
  approximateModelBounds, bindInochiParameters, cameraFor, driveInochiParameters,
  readInochiPuppet, resolveInochiModel, type Inochi2DPackage, type ModelBounds,
} from './inochi2dModel';

type Runtime = {
  load_model(bytes: Uint8Array): void;
  resize(width: number, height: number, ratio: number): void;
  set_camera_transform(x: number, y: number, scale: number): void;
  resolve_parameter_handle_by_name(name: string): number;
  set_parameter_vec2_by_handle(handle: number, x: number, y: number): void;
  tick(time: number): void;
  free(): void;
};
type RuntimeModule = {
  default(): Promise<unknown>;
  Inochi2dRuntime: new (canvas: HTMLCanvasElement) => Runtime;
};
const runtimePath = '/assets/inochi2d/inochi2d.js';
let installedRuntime: Promise<RuntimeModule> | undefined;

function loadRuntime() {
  // Never execute a URL from character.json or fetch a public CDN at runtime.
  const installedURL = new URL(runtimePath, location.origin).href;
  installedRuntime ??= (import(/* @vite-ignore */ installedURL) as Promise<RuntimeModule>)
    .then(async module => { await module.default(); return module; });
  return installedRuntime;
}

function mountRuntime(module: RuntimeModule, canvas: HTMLCanvasElement) {
  const originalGetContext = canvas.getContext;
  const patched = new WeakSet<WebGL2RenderingContext>();
  canvas.getContext = function (this: HTMLCanvasElement, context: string, options?: unknown) {
    const getContext = originalGetContext as (this: HTMLCanvasElement, id: string, options?: unknown) => RenderingContext | null;
    const gl = getContext.call(this, context, options);
    if (gl instanceof WebGL2RenderingContext && !patched.has(gl)) {
      const setTextureParameter = gl.texParameteri.bind(gl);
      // Inox2D's desktop clamp-to-border value is not part of WebGL2.
      gl.texParameteri = (target, property, value) => setTextureParameter(target, property,
        (property === gl.TEXTURE_WRAP_S || property === gl.TEXTURE_WRAP_T) && value === 0x812d
          ? gl.CLAMP_TO_EDGE : value);
      patched.add(gl);
    }
    return gl;
  } as typeof canvas.getContext;
  try {
    return new module.Inochi2dRuntime(canvas);
  } finally {
    canvas.getContext = originalGetContext;
  }
}

function measureSilhouette(runtime: Runtime, gl: WebGL2RenderingContext, approximate: ModelBounds): ModelBounds {
  const sampleSize = 192;
  const centerX = (approximate.left + approximate.right) / 2;
  const centerY = (approximate.top + approximate.bottom) / 2;
  const scale = sampleSize * 0.84 / Math.max(approximate.right - approximate.left, approximate.bottom - approximate.top);
  runtime.resize(sampleSize, sampleSize, 1);
  runtime.set_camera_transform(-centerX, -centerY, scale);
  runtime.tick(0);
  const pixels = new Uint8Array(sampleSize * sampleSize * 4);
  gl.readPixels(0, 0, sampleSize, sampleSize, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
  const box = { left: sampleSize, top: sampleSize, right: -1, bottom: -1 };
  for (let row = 0; row < sampleSize; row += 1) {
    for (let x = 0; x < sampleSize; x += 1) {
      if (pixels[(row * sampleSize + x) * 4 + 3] < 20) continue;
      const y = sampleSize - row - 1;
      box.left = Math.min(box.left, x);
      box.right = Math.max(box.right, x);
      box.top = Math.min(box.top, y);
      box.bottom = Math.max(box.bottom, y);
    }
  }
  if (box.right < 0) throw new Error('The Inochi2D renderer produced no visible image.');
  if (box.left === 0 || box.top === 0 || box.right === sampleSize - 1 || box.bottom === sampleSize - 1) {
    return approximate;
  }
  return {
    left: centerX + (box.left - sampleSize / 2) / scale,
    right: centerX + (box.right + 1 - sampleSize / 2) / scale,
    top: centerY + (box.top - sampleSize / 2) / scale,
    bottom: centerY + (box.bottom + 1 - sampleSize / 2) / scale,
  };
}

type Cue = { expression?: string; pointing: boolean };
type Props = Cue & {
  directory: string;
  rig: Inochi2DPackage;
  name: string;
  ready: boolean;
  onReady: () => void;
  onFallback: () => void;
};

const clampDirection = (value: number) => Math.max(-1, Math.min(1, value));

export default function Inochi2DAvatarEngine({ directory, rig, name, ready, expression, pointing, onReady, onFallback }: Props) {
  const view = useRef<HTMLCanvasElement>(null);
  const cue = useRef<Cue>({ expression, pointing });
  const requestRender = useRef<() => void>(undefined);

  useEffect(() => {
    cue.current = { expression, pointing };
    requestRender.current?.();
  }, [expression, pointing]);

  useEffect(() => {
    const canvas = view.current;
    if (!canvas) return;
    const controller = new AbortController();
    const motion = matchMedia('(prefers-reduced-motion: reduce)');
    let animation = 0;
    let runtime: Runtime | undefined;
    let resizeObserver: ResizeObserver | undefined;
    let intersectionObserver: IntersectionObserver | undefined;
    let unsubscribeMouth: (() => void) | undefined;
    let unsubscribeFocus: (() => void) | undefined;
    let onVisibility: (() => void) | undefined;

    const fallback = (error: unknown) => {
      if (controller.signal.aborted) return;
      cancelAnimationFrame(animation);
      console.warn('Inochi2D avatar is using its static portrait.', error);
      onFallback();
    };

    async function initialize(canvas: HTMLCanvasElement) {
      if (typeof WebGL2RenderingContext === 'undefined') throw new Error('Inochi2D requires WebGL2.');
      const modelURL = resolveInochiModel(directory, rig.model);
      const [module, response] = await Promise.all([loadRuntime(), fetch(modelURL, { signal: controller.signal, redirect: 'error' })]);
      if (!response.ok) throw new Error('Inochi2D model could not be loaded.');
      const bytes = new Uint8Array(await response.arrayBuffer());
      controller.signal.throwIfAborted();
      const puppet = readInochiPuppet(bytes);
      const drawing = mountRuntime(module, canvas);
      runtime = drawing;
      drawing.load_model(bytes);
      const gl = canvas.getContext('webgl2');
      if (!gl) throw new Error('Inochi2D requires WebGL2.');
      const bounds = measureSilhouette(drawing, gl, approximateModelBounds(puppet.nodes));
      const parameters = bindInochiParameters(puppet, rig);
      const handles = new Map<string, number>();
      const applied = new Map<number, [number, number]>();
      const activeExpressions = rig.expressions ?? {};
      let mouthInput = 0;
      let mouth = 0;
      let point = 0;
      let gazeX = 0;
      let gazeY = 0;
      let target: { x: number; y: number } | null = null;
      let visible = false;
      let width = 0;
      let height = 0;
      let ratio = 0;
      let painted = false;

      let previousTime = 0;
      let clock = 0;
      const canDraw = () => !controller.signal.aborted && visible && !document.hidden;
      const queue = () => {
        if (!animation && canDraw()) animation = requestAnimationFrame(render);
      };
      const render = (time: number) => {
        animation = 0;
        if (!canDraw()) return;
        if (!motion.matches && previousTime && time - previousTime < 1000 / 77) {
          // Soft cap high-refresh displays without halving 60 Hz cadence.
          queue();
          return;
        }
        const delta = previousTime ? Math.min(time - previousTime, 48) : 16;
        previousTime = time;
        clock += motion.matches ? 0 : delta;

        try {
          const rect = canvas.getBoundingClientRect();
          const nextWidth = Math.round(canvas.clientWidth);
          const nextHeight = Math.round(canvas.clientHeight);
          if (!nextWidth || !nextHeight) return;
          const nextRatio = Math.min(devicePixelRatio || 1, 1.5);
          if (width !== nextWidth || height !== nextHeight || ratio !== nextRatio) {
            width = nextWidth;
            height = nextHeight;
            ratio = nextRatio;
            drawing.resize(width, height, ratio);
            const camera = cameraFor(bounds, canvas.width, canvas.height, rig.camera);
            drawing.set_camera_transform(camera.x, camera.y, camera.scale);
          }
          const nextX = target ? clampDirection((target.x - rect.left - rect.width / 2) / (rect.width * 1.2)) : 0;
          const nextY = target ? clampDirection((target.y - rect.top - rect.height * 0.38) / (rect.height * 0.66)) : 0;
          const gazeFollow = motion.matches ? 1 : 1 - Math.exp(-delta / 125);
          gazeX += (nextX - gazeX) * gazeFollow;
          gazeY += (nextY - gazeY) * gazeFollow;
          mouth += (mouthInput - mouth) * (1 - Math.exp(-delta / (mouthInput > mouth ? 38 : 85)));
          const blink = motion.matches ? 0 : Math.max(0, 1 - Math.abs(clock % 4230 - 4105) / 110);
          const breath = motion.matches ? 0 : (1 - Math.cos(clock * 2 * Math.PI / 4900)) / 2;
          const active = cue.current;
          const pointTarget = active.pointing ? 1 : 0;
          point = motion.matches || Math.abs(pointTarget - point) < 0.001 ? pointTarget
            : point + (pointTarget - point) * (1 - Math.exp(-delta / 82));
          const values = driveInochiParameters(parameters, activeExpressions[active.expression ?? 'neutral'], {
            mouth: motion.matches ? 0 : mouth,
            blink, lookX: gazeX, lookY: gazeY, breath, point,
          });
          for (const parameter of parameters.byName.values()) {
            const value = values.get(parameter);
            let handle = handles.get(parameter.name);
            // Reset parameters authored by an outgoing expression as well as setting the new cue.
            if (!value && handle === undefined) continue;
            if (handle === undefined) {
              handle = drawing.resolve_parameter_handle_by_name(parameter.name);
              handles.set(parameter.name, handle);
            }
            const [x, y] = value ?? parameter.defaults;
            const last = applied.get(handle);
            if (last && Math.abs(last[0] - x) < 0.0005 && Math.abs(last[1] - y) < 0.0005) continue;
            drawing.set_parameter_vec2_by_handle(handle, x, y);
            applied.set(handle, [x, y]);
          }
          drawing.tick(clock);
          if (!painted) {
            painted = true;
            onReady();
          }
          if (!motion.matches) queue();
        } catch (error) {
          fallback(error);
        }
      };

      const updateVisibility = () => {
        if (canDraw()) queue();
        else {
          cancelAnimationFrame(animation);
          animation = 0;
          previousTime = 0;
        }
      };
      onVisibility = updateVisibility;
      requestRender.current = queue;
      const stage = canvas.closest('.galgame-stage');
      if (stage) unsubscribeFocus = subscribeStageFocus(stage, point => { target = point; queue(); });
      unsubscribeMouth = audioEngine.subscribeMouth(level => {
        mouthInput = audioEngine.getState().beat ? level : 0;
      });
      resizeObserver = new ResizeObserver(queue);
      resizeObserver.observe(canvas);
      intersectionObserver = new IntersectionObserver(([entry]) => {
        visible = entry.isIntersecting;
        updateVisibility();
      });
      intersectionObserver.observe(canvas);
      document.addEventListener('visibilitychange', updateVisibility);
      motion.addEventListener('change', updateVisibility);
    }

    canvas.addEventListener('webglcontextlost', fallback);
    void initialize(canvas).catch(fallback);
    return () => {
      controller.abort();
      cancelAnimationFrame(animation);
      if (onVisibility) {
        document.removeEventListener('visibilitychange', onVisibility);
        motion.removeEventListener('change', onVisibility);
      }
      canvas.removeEventListener('webglcontextlost', fallback);
      intersectionObserver?.disconnect();
      resizeObserver?.disconnect();
      unsubscribeMouth?.();
      unsubscribeFocus?.();
      requestRender.current = undefined;
      runtime?.free();
    };
  }, [directory, rig, onReady, onFallback]);

  return <canvas ref={view} className="lesson-avatar__inochi" role="img" aria-label={name} aria-hidden={!ready}
    style={{ visibility: ready ? 'visible' : 'hidden' }} />;
}
