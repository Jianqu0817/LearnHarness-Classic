# Assets & Media License / 美术与模型资产协议

Copyright (c) 2026 Misakago / LangCore Live2D Studio Contributors. All Rights Reserved where applicable.

This repository uses a **Dual-Scope Licensing Model** that separates **Source Code** from **Character Artwork, Model Assets, and Brand Media**.

---

## 1. Source Code (`LICENSE`)

All source code, WebGL2 rendering engine, physics simulation, face-tracking integration, build scripts, and Agent Skills (including but not limited to `src/`, `scripts/`, `.agents/`, `index.html`, and configuration files) are licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0)**. See [`../LICENSE`](../LICENSE) for the full text.

- If you run a modified version of this software as a **network service / hosted SaaS** (commercial or non-commercial), AGPL-3.0 requires you to make the complete corresponding source code of your modified version available to users.
- **Commercial Dual License**: If you wish to embed this software into a closed-source commercial product or operate a proprietary SaaS without open-sourcing your modifications under AGPL-3.0, please contact the maintainers to obtain a commercial license.

---

## 2. Character Artwork, Live2D Parts & Showcase Media (`CC BY-NC-ND 4.0`)

The following visual, character, and demonstration assets are **excluded from AGPL-3.0** and are licensed separately under **Creative Commons Attribution-NonCommercial-NoDerivatives 4.0 International (CC BY-NC-ND 4.0)** (<https://creativecommons.org/licenses/by-nc-nd/4.0/>):

- `public/model/parts/**` (character layered PNG parts)
- `public/model/rig.json` (character-specific rig configuration)
- `public/characters/**` (standalone character pack layered PNG parts, portraits, and `rig.json` manifests, unless explicitly marked otherwise inside that character pack directory)
- `docs/hero-banner.jpg`, `docs/demo-preview.gif`, `docs/studio-desktop.png`, `docs/studio-mobile.png`
- Any future community/official character showcase assets placed under `presets/**` or `gallery/**` (unless explicitly marked otherwise inside that preset directory)

**What this means / 这意味着：**
- ✅ **Allowed / 允许**：Personal learning, non-commercial research, local testing, and sharing with attribution (个人学习、非商业研究、本地运行测试与署名展示).
- ❌ **Not Allowed / 禁止**：Using the included character designs, layered PNGs, or brand showcase images in commercial products, paid SaaS offerings, merchandise, or redistributing modified character art without explicit written permission (未经书面授权，禁止将仓库内角色立绘、拆分层素材或演示图用于任何商业产品、收费 SaaS、周边售卖或二次分发).

---

## 3. Trademarks & Brand Identity

Names, logos, and brand marks of **LangCore (语核科技)** and **Noumi** remain the exclusive property of their respective owners (**All Rights Reserved**). Neither the AGPL-3.0 code license nor the CC BY-NC-ND 4.0 asset license grants any trademark rights.

---

## 4. Third-Party Components

Third-party binaries and models bundled for offline execution retain their original upstream licenses:

- `public/mediapipe/**` (Google MediaPipe Face Landmarker model and WASM runtime): **Apache License 2.0**.
