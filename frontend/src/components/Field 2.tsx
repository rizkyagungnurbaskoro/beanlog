import { cloneElement, isValidElement, useId, type ReactElement, type ReactNode } from 'react'

interface FieldProps {
  label: string
  required?: boolean
  hint?: ReactNode
  error?: string
  className?: string
  unit?: string
  /** A single input/select/textarea; it receives id, aria-invalid and aria-describedby. */
  children: ReactElement<Record<string, unknown>>
}

export function Field({ label, required = false, hint, error, className, unit, children }: FieldProps) {
  const id = useId()
  const hintId = hint ? `${id}-hint` : undefined
  const errorId = error ? `${id}-error` : undefined
  const describedBy = [hintId, errorId].filter(Boolean).join(' ') || undefined
  const control = isValidElement(children)
    ? cloneElement(children, {
        id,
        'aria-invalid': error ? true : undefined,
        'aria-describedby': describedBy,
        'aria-required': required || undefined,
      })
    : children
  return (
    <div className={['field', className].filter(Boolean).join(' ')}>
      <label className="field__label" htmlFor={id}>
        <span>{label}</span>
        {/* the leading space makes the accessible name "Roaster Optional", not "RoasterOptional" */}
        {required ? <span className="field__required"> Required</span> : <span className="field__optional"> Optional</span>}
      </label>
      {unit ? (
        <div className="input--unit">
          {control}
          <span className="input__unit" aria-hidden="true">
            {unit}
          </span>
        </div>
      ) : (
        control
      )}
      {hint && (
        <p className="field__hint" id={hintId}>
          {hint}
        </p>
      )}
      {error && (
        <p className="field__error" id={errorId}>
          {error}
        </p>
      )}
    </div>
  )
}
