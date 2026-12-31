# Zappa adaptation

The official Team Management SaaS Landing Page template was downloaded with:

```
npx @21st-dev/cli@latest login
npx @21st-dev/cli@latest template add team-management-saas-landing-page
```

Original source and attribution are retained in `summit-teams-template/` (Kedhareswer Naidu, MIT). The example imports were resolved relatively so the downloaded examples typecheck in this existing project.

Zappa's `/waitlist` adapts the template's cinematic inset hero frame, media/glow/fade layers, transparent navigation, eyebrow/tag, line-based centered title, pill CTA and scroll cue in `components/originkit/ui/cta-02/section-cta.tsx` and `cta-02.module.css`. Unrelated team-management content, pricing and testimonials are not loaded. The existing functional waitlist form is immediately below the hero and concise Zappa setup explanation. Authentication and launch-mode gating are unchanged.

The static image at `public/images/zappa-alpine-sunset.png` is an original generated with the built-in image generation tool, avoiding external image requests. Prompt: photorealistic cinematic panoramic snowy alpine mountain ridges at warm peach/golden sunset, dominant peak slightly right, cloud-filled valleys, mauve dusk sky, dark foreground, simple darker upper sky for white text, no people/buildings/text/logos/interface. The image is static; no floating pictures, canvas animation or GSAP effects are loaded.

`react` and `gsap`, the template's dependencies, are already installed; no additional packages are needed. Run `npm run dev -- --hostname 127.0.0.1 --port 3107` from the Zappa repository root and open `http://127.0.0.1:3107/waitlist`.
