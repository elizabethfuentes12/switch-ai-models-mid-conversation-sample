# Web UI

One static page: `index.html`, `app.js`, `style.css`. No build step, so the same files are served
by the FastAPI app in plan 3 and uploaded as is to S3 in plan 4. Status: planned (phase 3). The tools and skills panel reads the live agent's tools and skills; what each mode exposes is in [docs/TOOLS-AND-SKILLS.md](../docs/TOOLS-AND-SKILLS.md#2-the-three-modes-compared).
