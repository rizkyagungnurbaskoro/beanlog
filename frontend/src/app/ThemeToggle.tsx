import { useId } from 'react'
import { THEME_CHOICES, type ThemeChoice } from './theme'

const LABELS: Record<ThemeChoice, string> = { system: 'System', light: 'Light', dark: 'Dark' }

export function ThemeToggle({
  value,
  onChange,
  className,
}: {
  value: ThemeChoice
  onChange: (choice: ThemeChoice) => void
  className: string
}) {
  // The shell renders one toggle per layout, so each needs its own radio group.
  const name = useId()
  return (
    <fieldset className={`theme-toggle ${className}`}>
      <legend className="visually-hidden">Theme</legend>
      {THEME_CHOICES.map((choice) => (
        <label key={choice} className="theme-toggle__option">
          <input
            type="radio"
            className="visually-hidden"
            name={name}
            value={choice}
            checked={value === choice}
            onChange={() => onChange(choice)}
          />
          {LABELS[choice]}
        </label>
      ))}
    </fieldset>
  )
}
