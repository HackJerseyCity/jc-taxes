import { createContext, useContext } from 'react'
import type { Ramp } from 'tk-gradient'

export type ThemeMode = 'dark' | 'light' | 'system'

export interface ThemeContextType {
  themeMode: ThemeMode
  actualTheme: 'light' | 'dark'
  toggleTheme: () => void
  /** The ramp in `c`, or `null` for the mode's default */
  customRamp: Ramp | null
  setColorRamp: (ramp: Ramp) => void
  /** Clears `c`, and the theme's saved ramp */
  resetColorRamp: () => void
}

export const ThemeContext = createContext<ThemeContextType | undefined>(undefined)

export function useTheme() {
  const context = useContext(ThemeContext)
  if (!context) {
    throw new Error('useTheme must be used within a ThemeProvider')
  }
  return context
}
