import { useContext, useEffect, useId, useRef, type ReactNode, type Ref } from 'react'
import { DialogNotice } from './dialog-notice'

interface DialogProps {
  open: boolean
  title: string
  /** Lets the owner move the focus to a title that has changed. */
  titleRef?: Ref<HTMLHeadingElement>
  description?: ReactNode
  onClose: () => void
  /** Prevent closing (Esc / backdrop) while a request is in flight. */
  busy?: boolean
  /** Wider panel for dialogs that hold a full parameter form. */
  size?: 'wide'
  children: ReactNode
}

/** Native modal <dialog>: the browser traps focus, Esc closes, focus returns to the opener. */
export function Dialog({ open, title, titleRef, description, onClose, busy = false, size, children }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const notice = useContext(DialogNotice)

  useEffect(() => {
    const node = ref.current
    if (!node || !open) return
    // The dialog may be unmounted rather than closed, so restore focus ourselves.
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
    if (!node.open) node.showModal()
    return () => {
      if (node.open) node.close()
      if (opener?.isConnected) opener.focus()
    }
  }, [open])

  return (
    <dialog
      ref={ref}
      className={size ? `dialog dialog--${size}` : 'dialog'}
      aria-labelledby={open ? titleId : undefined}
      onCancel={(event) => {
        event.preventDefault()
        if (!busy) onClose()
      }}
      onClick={(event) => {
        if (event.target === ref.current && !busy) onClose()
      }}
    >
      {open && (
        <div className="dialog__inner">
          <div className="dialog__head">
            <h2 id={titleId} ref={titleRef} tabIndex={titleRef ? -1 : undefined}>{title}</h2>
            {description && <p>{description}</p>}
          </div>
          {notice}
          {children}
        </div>
      )}
    </dialog>
  )
}
