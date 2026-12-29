// The map's color ramps: the defaults, and `c`, a custom ramp in the URL. The defaults mix in sRGB, as they always
// have, so colors stay as they were; an edit may pick another space or a preset.
import { PRESETS, rampCodec, type Gradient, type Ramp, type Stop } from 'tk-gradient'

/** A gradient for each theme */
export type ByTheme = { dark: Gradient, light: Gradient }

// Stops without a space mix in sRGB, so old links color as they did. `init` matters only to `encode` and
// `decode(undefined)`, which `cParam` doesn't use.
const rampParam = rampCodec({ init: { stops: [] }, presets: PRESETS, space: 'rgb' })

/** A ramp as `c` (after its `l`) and storage hold it: a preset's name, or `value hex value hex …` */
export const encodeRamp = rampParam.encodeExplicit

/** A ramp from `c` or storage, or `null` for a value that isn't one */
export function decodeRamp(s: string): Ramp | null {
  return rampParam.accepts(s) ? rampParam.decode(s) : null
}

// Neutral → red → yellow → green, in each theme
const HUES = {
  dark: ['#606060', '#ff0000', '#ffd91a', '#00ff00'],
  light: ['#ffffff', '#ff4747', '#e6be00', '#00d600'],
} as const

/** The four hues at the given values, for each theme */
export function rampAt(values: readonly [number, number, number, number]): ByTheme {
  const at = (hues: readonly string[]): Gradient => ({
    stops: values.map((v, i): Stop => [v, hues[i]]),
    space: 'rgb',
  })
  return { dark: at(HUES.dark), light: at(HUES.light) }
}

/** $/sqft's ramp, and any mode's without one of its own */
export const DEFAULT_RAMP = rampAt([0, 3.8, 9.9, 92.6])

/** `c`: a custom ramp, after an `l` if it was made in the light theme. No preset's name starts with `l`. */
export type ThemeRamp = { light: boolean, ramp: Ramp | null }

export const cParam = {
  decode: (s: string | undefined): ThemeRamp => {
    if (!s) return { light: false, ramp: null }
    if (s.startsWith('l')) {
      const rest = s.slice(1)
      return { light: true, ramp: rest ? decodeRamp(rest) : null }
    }
    return { light: false, ramp: decodeRamp(s) }
  },
  encode: ({ light, ramp }: ThemeRamp): string | undefined => {
    if (!light && !ramp) return undefined
    const s = ramp ? encodeRamp(ramp) : ''
    return light ? `l${s}` : s
  },
}
