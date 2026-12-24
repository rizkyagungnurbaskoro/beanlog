import { createContext, type ReactNode } from 'react'

/** A page's warning, repeated inside its open dialog: a modal dialog makes the page behind it inert. */
export const DialogNotice = createContext<ReactNode>(null)
