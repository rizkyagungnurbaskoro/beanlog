import { parseThemeChoice, THEME_CHOICES, type ThemeChoice } from './theme'

const LABELS: Record<ThemeChoice, string> = { system: 'System', light: 'Light', dark: 'Dark' }

// A select, so the three choices fit in the header on a phone.
export function ThemeToggle({ value, onChange }: { value: ThemeChoice; onChange: (choice: ThemeChoice) => void }) {
  return (
    <select
      className="theme-toggle"
      aria-label="Theme"
      value={value}
      onChange={(event) => onChange(parseThemeChoice(event.target.value))}
    >
      {THEME_CHOICES.map((choice) => (
        <option key={choice} value={choice}>
          {LABELS[choice]}
        </option>
      ))}
    </select>
  )
}
