# Adopt `tk-gradient` for the map's color gradient

From the hccs-tk session, 2026-12-29.

## Why

jc-taxes' `www/src/GradientEditor.tsx` and `www/src/gradient.ts` (about 400 lines) were the model for [`tk-gradient`], HCCS's shared color-ramp package. tk-gradient adds what jc-taxes' editor lacks:
- **Touch.** Handles drag by pointer events with capture, so they move on phones. jc-taxes' listen for the mouse only.
- **Keyboard.** Each handle is a slider: Tab to it, then arrows (Shift for bigger steps), Home/End, Delete.
- **Mixing in OKLab or OKLCH**, as well as sRGB.
- **Presets** (viridis, inferno, magma, cividis, greys) and a reverse button.
- **Real tooltips** (tk-tooltip, on floating-ui) instead of `title=`.
- A stop added on the bar takes the color already there, not gray.

path already uses it for its by-month year colors. Adopting it deletes both files here. The map's default colors and old `?c=` links stay as they are.

## Pin

In `www/package.json`, both at the same tk dist commit (pin every tk package together):

```json
"tk-gradient": "github:hudcostreets/tk#cb57413289b89f7ecc1b000e7334429a95bf46de&path:/js/packages/tk-gradient",
"tk-tooltip": "github:hudcostreets/tk#cb57413289b89f7ecc1b000e7334429a95bf46de&path:/js/packages/tk-tooltip"
```

The spec first pinned `e6bb1b4`. Adopting it turned up three things, which tk fixed in `9ab7241` (dist `c86a3f7`): see "Outcome".

The pin then moved to dist `cb57413` (tk `2783f91`), for tk-gradient's in-page color picker: see "Outcome".

Then import `tk-gradient/style.css` and `tk-tooltip/style.css` once (e.g. in `main.tsx`). tk-tooltip depends on `@floating-ui/react`, which jc-taxes already has.

References:
- tk-gradient's [README], with every function and prop.
- tk's demo, whose "Dollars" ramp is modeled on jc-taxes': themed RGB stops, a scale select, a legacy `?c=` link. Its source is [`js/demo/src/gradients.tsx`][demo-src]; if tk's dev server is up, it's at http://m3:5445/#tk-gradient.

## What maps to what

### Types and functions (`gradient.ts` goes away)

| jc-taxes | tk-gradient |
|---|---|
| `ColorStop { value, color: [r, g, b] }` | `Stop`: `[value, '#rrggbb']`. A ramp is a `Gradient`, `{ stops, space: 'rgb' }`. |
| `ScaleType` | `Scale`: the same three names, with the same math (`log` is `log1p` of the distance from the low end). |
| `valueToPosition(v, max, scale, min)`, `positionToValue` | `position(v, { domain: [min, max], scale })`, `valueAt` |
| `interpolateColor` | `lookup` (see "Coloring the map") |
| `rgbToHex`, `hexToRgb` | `toHex`, `parseHex` |
| `encodeStops`, `decodeStops` | `rampCodec` (see "URL and storage") |
| `DEFAULT_STOPS_DARK` / `_LIGHT`, `RAMP_DARK` / `_LIGHT`, `stopsAt`, each `MODE_DEFAULTS[…].stops`, `YR_BUILT_CONFIG.stops` | The same stops, in hex, as `Themed<Gradient>`: `{ dark: Gradient, light: Gradient }`. `forTheme(t, dark)` picks one. Give each `space: 'rgb'`, so the defaults look exactly as they do now. |

### The editor's props

| jc-taxes | tk-gradient |
|---|---|
| `stops`, `setStops` | `value`, `onChange`. `value` is a `Ramp`: a `Gradient`, or a preset's name. |
| `scale`, `setScale` | `scale`, `onScale` (passing `onScale` shows the scale select) |
| `min`, `max` | `domain={[colorMin, colorMax]}` |
| `prefix`, `metricLabel`, `format` | A single `format` for the ends, the tips and the selected stop. For example, years: `String`; totals: `abbr`; otherwise ``v => `$${+v.toFixed(2)}${metricLabel}` ``. Today only the max end gets `metricLabel`; with one `format`, both ends do. |
| `onReset` | `initial`: the mode's default for the theme. The ↺ shows while `value` differs from it, and calls `onChange(initial)` (see "Reset" below). |
| `roundStop`, `stopStep` | `step`. By default it's a thousandth of the domain, rounded down to a power of ten (see below). Pass `step={1}` for years, which would otherwise get 0.1. |
| `title=` on handles | `Tip={Tooltip}`, from tk-tooltip |
| (none) | `presets={PRESETS}`, `reverse`, `spaces`, `dark={actualTheme === 'dark'}` |

Default `step` by domain:

| Domain | Step | Modes |
|---|---|---|
| `[0, 300]` | $0.1 | $/sqft, as today |
| `[0, 20]` and `[0, 10]` | $0.01 | census-block and ward $/sqft |
| `[0, 15000]` | $10 | per capita |
| `[0, 9000]` | $1 | per capita |
| `[0, 20e6]` | $10k | block and census-block totals |
| `[0, 2e6]` and `[0, 1e6]` | $1k | lot and unit totals |
| `[0, 450e6]` | $100k | ward totals |

Every default stop is already a multiple of its step except ward per-capita's 1273.7 and 6834.5. A stop snaps to the step only when someone edits it.

## URL and storage

`c` keeps its format.

Make one codec:

```ts
const rampParam = rampCodec({ init: { stops: [] }, presets: PRESETS, space: 'rgb' })
```

- **Reading.** It reads today's `value hex …` and the older `value:hex,…`, and mixes either in RGB as now.
- **Writing.** It writes RGB stops in today's form: sorted, values as `+v.toPrecision(8)`, hex without `#`. A gradient in another space gets the space's name first (`oklab 0 606060 …`). A preset is written as its name (`viridis`, or `inferno_r` reversed).
- **The `l` light-theme prefix** stays in `cParam`, around the codec. Strip the `l`, then use `rampParam.accepts(rest) ? rampParam.decode(rest) : null`, and encode with `rampParam.encodeExplicit(ramp)`. `init` only matters to `encode` and `decode(undefined)`, which this doesn't use. No preset name starts with `l`, so the prefix stays unambiguous; keep it that way if you add presets of your own.
- **Storage.** Use the same `decode` / `encodeExplicit` for localStorage's `jc-taxes-stops-${theme}` and for the sessionStorage saves (`cb:*` and the per-mode `c`).
- **Custom stops become a `Ramp`.** Resolve one before coloring: `resolve(ramp, PRESETS, { dark, domain, scale })` spreads a preset's 0–1 stops over the current domain and scale, so one preset works in every mode. A `Gradient` comes back as it is.

**Reset.** In the handler you pass as `onChange`, use `sameRamp(next, initial) ? resetColorStops() : setColorStops(next)`. That way ↺ still clears `c` and the theme's localStorage entry, as `onReset` did.

## Coloring the map

`colorOf` colors every parcel through `interpolateColor`, on each recolor and on each frame of a year tween. tk's `colorAt` returns hex and takes about 4.5× as long. `lookup` returns `[r, g, b]` and is faster than either. As of `c86a3f7` it finds a value's two stops as `colorAt` does, then mixes them exactly in sRGB; in OKLab and OKLCH it interpolates between 256 samples per segment:

```ts
const along = { domain: [colorMin, colorMax], scale: colorScale } as const
const rgbAt = useMemo(
  () => lookup(resolve(colorRamp, PRESETS, { dark, ...along }), along),
  [colorRamp, dark, colorMin, colorMax, colorScale],
)
// in colorOf
const [r, g, b] = rgbAt(value)
return [r, g, b, alpha]
```

Measured on 100k values with jc-taxes' dark ramp (`block:total` log, `census-block:per_capita` sqrt, `lot:per_sqft` log):

| | ms per 100k values | Largest difference from today's colors |
|---|---|---|
| `interpolateColor` today | 12–15 | (none) |
| `colorAt` in `'rgb'` | 63–69 | 0 |
| `lookup` at `e6bb1b4` (4096 samples along the bar, nearest) | about 2 | 1/255 at each mode's default scale; up to 5/255 on others |
| `lookup` at `c86a3f7` | about 3.5 | 0 in sRGB, on every mode, theme and scale |

In metric modes `colorOf` passes `maxVal` with a low end of 0. That equals `[colorMin, colorMax]` there, so one `along` covers both branches. Swap `colorStops` in `fillColorTriggers` for `rgbAt`.

## Styling

Give the editor jc-taxes' input look. Set these on `.tk-gr`, so they pick up the theme's vars:

```css
.tk-gr {
  --tk-gr-control-bg: var(--input-bg);
  --tk-gr-control-fg: var(--text-primary);
  --tk-gr-control-border: var(--input-border);
  --tk-gr-control-radius: 4px;
  --tk-gr-control-padding: 2px 6px;
  --tk-gr-control-font-size: 12px;
  --tk-gr-mark-fg: var(--text-secondary);
}
```

The README's "Styling" section lists the rest (bar height, handle width, the selected handle's outline).

## Left out

- **`floor` (contrast warnings).** The map draws on a basemap, not one background color, so there's nothing single to check against.
- **Moving jc-taxes' defaults to OKLab.** They stay `space: 'rgb'`, so nothing changes until someone picks a space. Whether the defaults should move is a separate decision; compare them in the editor first.

## Acceptance

- `www/src/gradient.ts` and `www/src/GradientEditor.tsx` are deleted, and nothing imports them.
- **Old links still work.** For example, `?c=0+606060+3.8+ff0000+9.9+ffd91a+92.6+00ff00`, the colon form `0:606060,3.8:ff0000,…`, and an `l`-prefixed one each decode to the same stops as before. The map's colors stay within 1/255 of before.
- **`c` behaves as before.** The default URL has no `c`. Editing a stop writes `c` in today's form. ↺ clears it and the theme's localStorage entry.
- **Saved stops survive switches.** Theme toggles, mode switches and color-by switches still save and restore custom stops.
- **New controls work.** The preset select, reverse and space select all work. A preset goes in `c` by name (`lviridis` in light mode).
- **Touch**, as a Pixel 7 in Playwright: a handle drags, a tap on the bar adds a stop, and a vertical swipe across the bar scrolls the panel instead.
- **Keyboard**: Tab reaches a handle, and the arrow keys move it.
- **e2e.**
  - "gradient shows year range when cb=yr_built" still passes: with `format={String}`, the end labels are `1870` and `2025`.
  - Add tests that decode old `c` values into exact stops, and that ↺ clears `c`.
- **Year tween.** Profile one tween: its frames take no longer than before.

## Back to tk

If anything is missing or awkward in tk-gradient, message the hccs-tk session rather than patching a local copy; fixes go in tk. Tell it too when this has landed (the commit and whether it's pushed), so it can record the adoption.

## Outcome

Done in jc-taxes `acdd63f` (branch `tk-gradient`, on top of `issue-3`), pinned at tk dist `c86a3f7`.

- `gradient.ts` and `GradientEditor.tsx` are gone. `www/src/ramps.ts` holds the default ramps (the same colors, in hex, `space: 'rgb'`), `rampAt` for the modes that reuse the four hues at other values, and `cParam`: `rampCodec` around the `l` prefix. The theme context holds `customRamp: Ramp | null`; `MapView` picks the mode's default for the theme when it's `null`.
- **Colors.** Against the old `interpolateColor`, on 100k values for every mode's ramp, both themes and all three scales: 0/255 difference at `c86a3f7`.
- **Old links.** `value hex …`, `value:hex,…` and `l`-prefixed links read as their exact stops (e2e). Editing a stop writes `c` in today's form; ↺ clears `c` and the theme's localStorage entry (e2e). Presets go in `c` by name (`viridis`, `viridis_r`, `lviridis`), and a space goes first (`oklab 0 606060 …`) (e2e).
- **Saved stops.** Theme toggles and color-by switches save and restore the custom ramp, checked in Chrome. There was no per-mode `c` save to carry over: a mode switch clears `c`, as before.
- **Keyboard.** At `e6bb1b4` a handle's arrow keys also reached use-kbd's `window` listener, so one press moved a stop and panned the map. tk now stops propagation of the keys a handle uses. The e2e test checks that a `window` `keydown` listener doesn't see them; it failed at `e6bb1b4` and passes at `c86a3f7`. Held arrows don't pan the map in headless Chrome, so the test can't watch `v` instead.
- **Touch** (Pixel 7 in Playwright, e2e): a handle drags, a tap on the bar adds a stop, and a vertical swipe across the bar leaves the stops alone. The settings panel has no max height, so it doesn't scroll; the swipe has nothing to scroll there. Each `touchMove` that moves a stop recolors the map, about 2.4 s in headless Chrome's software GL at the phone's pixel ratio, so the drag test moves 3 times.
- **Year tween** (lot view, real data, 8 tweens, headless Chromium on the same machine): median frame interval 31.5–31.7 ms against 32.2–33.3 ms before, and script time 4.30–4.31 s against 4.28–4.44 s. No slower. (In Claude-in-Chrome's tab `requestAnimationFrame` didn't fire, so it couldn't be profiled there.)
- **Also.** `MapView` now imports use-prms' `Param` type, which it used without importing. That removes 33 of `tsconfig.app.json`'s 52 lines of errors, some of which `Scale` would otherwise have inherited.
- e2e: 47 pass against a build.
- **Color picker** (dist `cb57413`). The selected stop's swatch opens tk's in-page OKLCH picker in place of `<input type="color">`: Lightness, Chroma and Hue sliders, a Hex field, an eyedropper on desktop Chromium, and the ramp's other colors as swatches. It previews live, including on Android, where the native dialog sent nothing until Set. Nothing changed in jc-taxes' code.
  - At dist `9167478` the picker's sliders let their arrow keys through to use-kbd, so one press on Hue panned the map. tk now stops them as it does for the handles. A new e2e test presses ArrowRight on Hue: the stop goes from `#ff0000` to `#fc1900`, and a `window` listener sees nothing. It failed at `9167478` and passes at `cb57413`.
  - On a Pixel 7 (Playwright), tapping the swatch no longer leaves its tooltip up; tk's button tips are now mouse-only.
  - Colors: still 0/255 against the old `interpolateColor` at `cb57413`.
  - Gradient e2e: 11 pass. At a load average of about 20, some timed out at 30 s on both pins. Back to back, the four slowest took 10–15 s at `9167478` and 17–18 s at `c86a3f7`.

[`tk-gradient`]: https://github.com/hudcostreets/tk/tree/main/js/packages/tk-gradient
[README]: https://github.com/hudcostreets/tk/blob/main/js/packages/tk-gradient/README.md
[demo-src]: https://github.com/hudcostreets/tk/blob/main/js/demo/src/gradients.tsx
