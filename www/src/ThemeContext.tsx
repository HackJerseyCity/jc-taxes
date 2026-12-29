import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useUrlState } from 'use-prms'
import type { Ramp } from 'tk-gradient'
import { cParam, decodeRamp, encodeRamp } from './ramps'
import { ThemeContext, type ThemeMode } from './theme'

const STORAGE_KEY = 'jc-taxes-theme'
const MODES: ThemeMode[] = ['dark', 'light', 'system']

function resolveTheme(mode: ThemeMode): 'dark' | 'light' {
  if (mode === 'system') {
    return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
  }
  return mode
}

function loadMode(): ThemeMode {
  const stored = localStorage.getItem(STORAGE_KEY)
  if (stored === 'dark' || stored === 'light' || stored === 'system') return stored
  return 'dark'
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [{ ramp: customRamp }, setThemeRamp] = useUrlState('c', cParam)
  const [themeMode, setThemeMode] = useState<ThemeMode>(loadMode)
  const [systemTheme, setSystemTheme] = useState<'dark' | 'light'>(() =>
    window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
  )

  // Listen for OS theme changes
  useEffect(() => {
    const mql = window.matchMedia('(prefers-color-scheme: dark)')
    const handler = (e: MediaQueryListEvent) => {
      setSystemTheme(e.matches ? 'dark' : 'light')
    }
    mql.addEventListener('change', handler)
    return () => mql.removeEventListener('change', handler)
  }, [])

  const actualTheme = useMemo<'dark' | 'light'>(
    () => themeMode === 'system' ? systemTheme : themeMode,
    [themeMode, systemTheme],
  )

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', actualTheme)
    // Also drive `color-scheme` so components that lean on system/semantic
    // colors (e.g. the @rdub/file-tree table on /files) follow the app theme
    // instead of defaulting to light.
    document.documentElement.style.colorScheme = actualTheme
  }, [actualTheme])

  const light = actualTheme === 'light'

  const toggleTheme = useCallback(() => {
    const curIdx = MODES.indexOf(themeMode)
    const nextMode = MODES[(curIdx + 1) % MODES.length]
    const nextTheme = resolveTheme(nextMode)
    const nextLight = nextTheme === 'light'
    // Save the current theme's custom ramp, and load the next theme's
    if (customRamp) {
      localStorage.setItem(`jc-taxes-stops-${actualTheme}`, encodeRamp(customRamp))
    }
    const saved = localStorage.getItem(`jc-taxes-stops-${nextTheme}`)
    setThemeRamp({ light: nextLight, ramp: saved ? decodeRamp(saved) : null })
    setThemeMode(nextMode)
    localStorage.setItem(STORAGE_KEY, nextMode)
  }, [themeMode, customRamp, actualTheme, setThemeRamp])

  const setColorRamp = useCallback((ramp: Ramp) => {
    setThemeRamp({ light, ramp })
  }, [light, setThemeRamp])

  const resetColorRamp = useCallback(() => {
    localStorage.removeItem(`jc-taxes-stops-${actualTheme}`)
    setThemeRamp({ light, ramp: null })
  }, [light, actualTheme, setThemeRamp])

  return (
    <ThemeContext.Provider value={{ themeMode, actualTheme, toggleTheme, customRamp, setColorRamp, resetColorRamp }}>
      {children}
    </ThemeContext.Provider>
  )
}
