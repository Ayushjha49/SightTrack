// Plain-language helpers for false-alarm rates, matching engines and photo quality.

export const FALSE_ALARM_OPTIONS = [
  { key: 'relaxed', name: 'Relaxed', label: '1 in 20', fpir: 0.05 },
  { key: 'balanced', name: 'Balanced', label: '1 in 100', fpir: 0.01 },
  { key: 'strict', name: 'Strict', label: '1 in 1,000', fpir: 0.001 },
] as const

export function falseAlarmLabel(fpir: number): string {
  const known = FALSE_ALARM_OPTIONS.find((o) => Math.abs(o.fpir - fpir) < 1e-9)
  return known ? known.label : `1 in ${Math.round(1 / fpir).toLocaleString('en-GB')}`
}

export const MODEL_LABELS: Record<string, { name: string; description: string }> = {
  arcface_r50: { name: 'ArcFace', description: 'The default. Most accurate on clear faces looking at the camera.' },
  sface: { name: 'SFace', description: 'Lighter and faster on a laptop.' },
  adaface_ir101: { name: 'AdaFace', description: 'Copes better with blurry or low-quality faces.' },
}

export function modelLabel(model: string | undefined): string {
  return (model && MODEL_LABELS[model]?.name) || model || 'Unknown'
}

/** Photo quality (0–1) in words. */
export function qualityWords(quality: number): string {
  if (quality >= 0.6) return 'Good photo'
  if (quality >= 0.35) return 'Fair photo'
  return 'Poor photo, matches will be less reliable'
}
