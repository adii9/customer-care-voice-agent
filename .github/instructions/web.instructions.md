---
applyTo: "web/**"
---

- Vite + TypeScript, no framework. `npm run build` type-checks; it must pass.
- Read API shapes from `server/app/api/routes.py` rather than guessing.
- Accessible controls (real buttons and labels, focus states); the Three.js orb respects `prefers-reduced-motion`.
- Render what the server sends; it already masks personal data. No new dependencies without a reason.
