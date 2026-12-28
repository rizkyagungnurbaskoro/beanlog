import { NavLink } from 'react-router'

export function HeaderLinks({ label, links }: {
  label: string
  links: readonly { to: string; label: string }[]
}) {
  return (
    <nav className="sub-nav page-header__links" aria-label={label}>
      {links.map((link) => (
        <NavLink key={link.to} to={link.to} end>
          {link.label}
        </NavLink>
      ))}
    </nav>
  )
}
