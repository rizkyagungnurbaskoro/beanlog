import { describe, expect, it } from 'vitest'
import { passwordProblem } from './passwordRules'

describe('passwordProblem', () => {
  it('requires the minimum length', () => {
    expect(passwordProblem('short', 12)).toMatch(/at least 12/i)
    expect(passwordProblem('a long enough passphrase', 12)).toBeNull()
  })
  it('refuses a blank password and the account email', () => {
    expect(passwordProblem(' '.repeat(14), 12)).toMatch(/blank/i)
    expect(passwordProblem('someone@example.com', 12, 'Someone@Example.com')).toMatch(/email/i)
  })
})
