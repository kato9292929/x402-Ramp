# VaultShield — hero section

Fullscreen hero for the VaultShield password manager.
React + TypeScript + Tailwind CSS + Framer Motion + lucide-react, built with Vite.

```bash
cd site
npm install
npm run dev      # dev server
npm run build    # static build -> ../docs/
```

## External resources

The page loads two assets from third-party hosts at runtime, as specified:

| Resource | Host |
|---|---|
| `Helvetica Now Display Bold` (heading font, `<link>` in `index.html`) | `db.onlinewebfonts.com` |
| Background video | `d8j0ntlcm91z4.cloudfront.net` |

`Inter` (300–900) is imported from Google Fonts in `src/index.css`.

Both of the first two hosts are unreachable from some networks. When the video
fails, the hero renders on a plain background; when the heading font fails, it
falls back to the generic `sans-serif` in `--font-heading`.

## Structure

- `src/components/Hero.tsx` — video background, heading, subtext, CTA, `fadeUp` variants
- `src/components/Navbar.tsx` — desktop nav + mobile slide-in sheet
- `src/components/Logo.tsx` — 32×32 SVG mark
