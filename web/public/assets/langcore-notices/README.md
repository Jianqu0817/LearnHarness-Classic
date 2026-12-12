# Nemuri in LearnHarness Classic

Renderer, rig parser, physics, and minimum dependency modules are from the local LangCore Studio checkout, base commit `bfff90880b38b0b2d6ed26f7e643dcc3e6d126b6` of https://github.com/Misakago/langcore-live2d-studio. Corresponding TypeScript files are under `web/src/theme/langcore-upstream/`. The LearnHarness adapter is in `web/src/theme/LangCoreAvatarEngine.tsx` and `langcoreAvatar.ts`. For Nemuri, the lower lashes follow the eye-white mesh. The upper lashes use a rest line sampled from the existing textures to follow the eyelid without compressing their stroke. Other packs retain the original blink path.

The Nemuri pack, rig and base textures come from the user-supplied local checkout's `src/characters/nemuri/pack.json` and `public/characters/nemuri/`. LearnHarness aligns its eye and brow anchors and bakes the isolated nose and resting-lip linework from the supplied 2160×3840 character reference. The reference-to-rig registration is `x = 216 + 0.6x`, `y = 0.6y`. Open-mouth layers use full base opacity because the original renderer already controls their fade. The static fallback is `assets-src/nemuri_v2/master_full_2k.png`; the body, hair and physics are unchanged. No original LangCore character textures, Studio UI, or face tracker are bundled for this character.

- [AGPL-3.0 source code license](./AGPL-3.0.txt)
- [Upstream artwork and model terms](./UPSTREAM-ASSETS-LICENSE.md); Nemuri's pack declares CC BY-NC-ND 4.0.
