import type { RiskLabel, RiskLevel } from '../api/types'

export const RISK_LABELS: Record<RiskLevel, RiskLabel> = {
  0: 'Low',
  1: 'Moderate',
  2: 'High',
  3: 'Severe',
  4: 'No Travel',
}

/**
 * Low is neutral grey (nothing to flag); hazards use one warm hue, light -> dark.
 * The 4-step hazard ramp passes the dataviz ordinal checks (monotone lightness, visible
 * steps, single hue, light end >= 2:1 on white). Colour is never used alone: every mark
 * that uses it also carries the level label (popups, table chips, legend).
 */
export const RISK_COLORS: Record<RiskLevel, string> = {
  0: '#8a9099',
  1: '#e98b45',
  2: '#cc5a28',
  3: '#a3321e',
  4: '#621a12',
}

/** Text colour that is legible on each risk fill. */
export const RISK_TEXT_ON: Record<RiskLevel, string> = {
  0: '#ffffff',
  1: '#0b0b0b',
  2: '#ffffff',
  3: '#ffffff',
  4: '#ffffff',
}

export const RISK_LEVELS: RiskLevel[] = [0, 1, 2, 3, 4]

export function riskLabel(level: RiskLevel): RiskLabel {
  return RISK_LABELS[level]
}
