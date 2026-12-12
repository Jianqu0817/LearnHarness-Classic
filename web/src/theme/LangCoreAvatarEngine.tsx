import { useEffect, useRef } from 'react';
import { audioEngine } from '../multimodal/audioEngine';
import { subscribeStageFocus } from './live2dBridge';
import { classroomGaze, closeupView, LangCoreClassroomDriver, LANGCORE_PHYSICS, LANGCORE_VIEW,
  loadLangCoreAvatar, teachingExpression, type LangCorePackage } from './langcoreAvatar';
import { Live2DPhysicsEngine } from './langcore-upstream/engine/physics';
import { Live2DWebGLRenderer } from './langcore-upstream/engine/webglRenderer';

type Props = {
  model: LangCorePackage; directory: string; expression: string; pose: string; pointing: boolean; closeup: boolean; speaking: boolean; beat?: number; question?: boolean;
  name: string; ready: boolean; onReady: () => void; onLoading: () => void; onFallback: () => void;
};
type Point = { x: number; y: number };

export default function LangCoreAvatarEngine({ model, directory, expression, pose, pointing, closeup, speaking, beat, question, name, ready, onReady, onLoading, onFallback }: Props) {
  const view = useRef<HTMLCanvasElement>(null);
  const face = teachingExpression(expression, pose);
  const cue = useRef({ expression: face, pointing, closeup, speaking, beat, question });
  const wake = useRef<() => void>(undefined);
  useEffect(() => {
    cue.current = { expression: face, pointing, closeup, speaking, beat, question };
    wake.current?.();
  }, [face, pointing, closeup, speaking, beat, question]);

  useEffect(() => {
    const canvas = view.current;
    if (!canvas) return;
    const controller = new AbortController();
    const preference = matchMedia('(prefers-reduced-motion: reduce)');
    const driver = new LangCoreClassroomDriver();
    const physics = new Live2DPhysicsEngine();
    const stage = canvas.closest('.galgame-stage');
    const cast = canvas.closest<HTMLElement>('.vn-stage__cast');
    let renderer: Live2DWebGLRenderer | undefined;
    let target: Point | null = null;
    let mouse: Point | null = null;
    let mouseTime = 0;
    let mouth = 0;
    let visible = false;
    let initialized = false;
    let painted = false;
    let frame = 0;
    let previous = 0;

    const fail = (error: unknown) => {
      if (controller.signal.aborted) return;
      controller.abort();
      cancelAnimationFrame(frame);
      console.warn('LangCore avatar is using its static portrait.', error);
      onFallback();
    };
    const canDraw = () => initialized && visible && !document.hidden && !controller.signal.aborted;
    const queue = () => { if (canDraw() && !frame) frame = requestAnimationFrame(draw); };
    const draw = (now: number) => {
      frame = 0;
      if (!canDraw() || !renderer) return;
      const reduced = preference.matches;
      const elapsed = previous ? (now - previous) / 1000 : 1 / 60;
      if (!reduced && previous && elapsed < 1 / 77) { queue(); return; }
      previous = now;
      const dt = Math.min(elapsed, 0.05);
      const rect = canvas.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const camera = cue.current.closeup && cast
        ? closeupView(rect.width, rect.height, cast.clientHeight, driver.pullback) : LANGCORE_VIEW;
      const pointer = target ?? (now - mouseTime < 1800 ? mouse : null);
      const gaze = pointer ? classroomGaze(pointer.x, pointer.y, rect, camera) : { x: 0, y: 0 };
      const params = driver.step(dt, { ...cue.current, ...gaze, mouth }, reduced);
      try {
        renderer.render(reduced ? params : physics.update(dt, params, LANGCORE_PHYSICS, true), camera);
        if (!painted) { painted = true; onReady(); }
        if (!reduced) queue();
      } catch (error) {
        fail(error);
      }
    };

    wake.current = queue;
    const resize = new ResizeObserver(queue);
    resize.observe(canvas);
    if (cast) resize.observe(cast);
    const updateVisibility = () => {
      if (canDraw()) queue();
      else {
        cancelAnimationFrame(frame);
        frame = 0;
        previous = 0;
      }
    };
    const intersection = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      updateVisibility();
    });
    intersection.observe(canvas);
    document.addEventListener('visibilitychange', updateVisibility);
    preference.addEventListener('change', updateVisibility);
    const hover = (event: Event) => {
      const pointer = event as PointerEvent;
      if (visible && !preference.matches && pointer.pointerType === 'mouse') {
        mouseTime = performance.now();
        mouse = { x: pointer.clientX, y: pointer.clientY };
        queue();
      }
    };
    const leave = () => { mouse = null; queue(); };
    stage?.addEventListener('pointermove', hover);
    stage?.addEventListener('pointerleave', leave);
    const endFocus = stage ? subscribeStageFocus(stage, value => { target = value; queue(); }) : undefined;
    const endMouth = audioEngine.subscribeMouth(value => {
      mouth = audioEngine.getState().beat ? value : 0;
      queue();
    });
    // Keep the canvas mounted during a transient GPU reset. The renderer restores
    // its program, but the rig textures must be uploaded again before first paint.
    let generation = 0;
    const contextLost = () => {
      generation++;
      initialized = false;
      painted = false;
      updateVisibility();
      onLoading();
    };
    canvas.addEventListener('webglcontextlost', contextLost);

    void (async () => {
      const { rig, render } = await loadLangCoreAvatar(directory, model, controller.signal);
      controller.signal.throwIfAborted();
      const upload = async () => {
        const current = generation;
        await engine.loadRig(rig, render);
        if (current !== generation || controller.signal.aborted) return;
        initialized = true;
        queue();
      };
      const engine = new Live2DWebGLRenderer(canvas, { onContextRestored: () => void upload().catch(fail) });
      renderer = engine;
      await upload();
    })().catch(fail);

    return () => {
      controller.abort();
      cancelAnimationFrame(frame);
      resize.disconnect();
      intersection.disconnect();
      document.removeEventListener('visibilitychange', updateVisibility);
      preference.removeEventListener('change', updateVisibility);
      canvas.removeEventListener('webglcontextlost', contextLost);
      stage?.removeEventListener('pointermove', hover);
      stage?.removeEventListener('pointerleave', leave);
      endFocus?.();
      endMouth();
      wake.current = undefined;
      renderer?.dispose();
    };
  }, [directory, model, onReady, onLoading, onFallback]);

  return <canvas ref={view} className="lesson-avatar__inochi" role="img" aria-label={name} aria-hidden={!ready}
    style={{ visibility: ready ? 'visible' : 'hidden' }} />;
}
